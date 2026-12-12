"""Checks service/llm.py against a fake OpenAI server on localhost: no key and no internet needed.

    python eval/test_llm_client.py

Covers: success with a schema, retry after 429 (Retry-After) and 500, a model refused as unknown → fallback
model, no retry on 401, insufficient_quota or a spent budget (spend limit), a hanging server → timeout within the deadline, broken JSON
output, a missing key, and that the key never appears in an error message.
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# The fake server stands in for api.openai.com; set before importing llm (it reads the env at import).
SCRIPT = []          # list of (status, body dict, headers) or "hang"; popped per request
SEEN = []            # request bodies


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        SEEN.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        step = SCRIPT.pop(0) if SCRIPT else (200, ok_body({"ok": True}), {})
        if step == "hang":
            time.sleep(5)
            return
        status, body, headers = step
        data = json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def ok_body(obj, model="fake-model"):
    return {"model": model, "choices": [{"message": {"content": json.dumps(obj)}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 7}}


def err_body(code, message="x"):
    return {"error": {"code": code, "message": message}}


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ["OPENAI_BASE_URL"] = f"http://127.0.0.1:{server.server_port}/v1"
os.environ["OPENAI_MODEL"] = "main-model"
os.environ["OPENAI_MODEL_FALLBACKS"] = "backup-model"
os.environ["LLM_ATTEMPT_TIMEOUT_S"] = "1.5"
os.environ.pop("HTTPS_PROXY", None), os.environ.pop("HTTP_PROXY", None)
os.environ.pop("https_proxy", None), os.environ.pop("http_proxy", None)
os.environ["NO_PROXY"] = "127.0.0.1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))
import llm  # noqa: E402

KEY = "sk-test-SECRET-123"
SCHEMA = {"name": "t", "strict": True, "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}},
                                                     "required": ["ok"], "additionalProperties": False}}
failures = []


def check(name, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {name} {detail}")
    if not condition:
        failures.append(name)


def run(script, **kwargs):
    SCRIPT[:] = script
    SEEN.clear()
    try:
        return llm.chat_json([{"role": "user", "content": "hi"}], **kwargs), None
    except llm.LLMError as error:
        return None, error


os.environ["OPENAI_API_KEY"] = KEY

result, error = run([(200, ok_body({"ok": True}), {})], schema=SCHEMA)
check("success with schema", result and result.data == {"ok": True} and result.attempts == 1)
check("schema sent as response_format", SEEN and SEEN[0]["response_format"]["json_schema"]["name"] == "t")
check("main model used first", SEEN and SEEN[0]["model"] == "main-model")

result, error = run([(429, err_body("rate_limit_exceeded"), {"retry-after": "0.2"}), (200, ok_body({"ok": True}), {})])
check("retry after 429", result and result.attempts == 2, str(error or ""))

result, error = run([(500, err_body("server_error"), {}), (200, ok_body({"ok": True}), {})])
check("retry after 500", result and result.attempts == 2, str(error or ""))

result, error = run([(404, err_body("model_not_found"), {}), (200, ok_body({"ok": True}, "backup-model"), {})])
check("unknown model -> fallback model", result and SEEN[1]["model"] == "backup-model", str(error or ""))

result, error = run([(404, err_body("model_not_found"), {}), (200, ok_body({"ok": True}), {})], model="backup-model")
check("helper call on the backup model -> main model when the backup is refused",
      result and [b["model"] for b in SEEN] == ["backup-model", "main-model"], str(error or ""))
check("model order for a helper call", llm.model_order("backup-model") == ["backup-model", "main-model"])

result, error = run([(429, err_body("rate_limit_exceeded"), {"retry-after": "0.1"}),
                     (503, err_body("server_error"), {"retry-after": "0.1"}), (200, ok_body({"ok": True}), {})])
check("main fails twice -> backup model", result and [b["model"] for b in SEEN] == ["main-model", "main-model", "backup-model"],
      str([b["model"] for b in SEEN]))

result, error = run([(401, err_body("invalid_api_key"), {})])
check("401 not retried", error and error.kind == "auth" and len(SEEN) == 1, str(error))
check("key not in error text", error and KEY not in str(error))

result, error = run([(429, err_body("insufficient_quota"), {})])
check("quota not retried", error and error.kind == "quota" and len(SEEN) == 1, str(error))

# A spent budget can never succeed, whatever code OpenAI puts on it (live 2026-12-12: a 429 "Your API key has
# reached its configured spend limit" was retried for ~32 s). It must fail at once, with no backup model either.
SPEND = "Your API key has reached its configured spend limit."
for label, body in [("spend limit, rate-limit code", err_body("rate_limit_exceeded", SPEND)),
                    ("spend limit, no code", {"error": {"message": SPEND, "type": "requests"}}),
                    ("quota only in type", {"error": {"message": "x", "type": "insufficient_quota", "code": None}}),
                    ("billing hard limit", err_body("billing_hard_limit_reached", "Billing hard limit has been reached")),
                    ("exceeded current quota text", err_body(None, "You exceeded your current quota, please check your plan and billing details."))]:
    started = time.monotonic()
    result, error = run([(429, body, {"retry-after": "5"})] * 5)
    took = time.monotonic() - started
    check(f"{label} -> quota, no retry", error and error.kind == "quota" and len(SEEN) == 1 and took < 1.0,
          f"({took:.2f} s, {len(SEEN)} request(s), {error})")

result, error = run([(429, err_body("rate_limit_exceeded", "Rate limit reached for requests per min"), {"retry-after": "0.1"}),
                     (200, ok_body({"ok": True}), {})])
check("plain rate limit still retried", result and result.attempts == 2, str(error or ""))

started = time.monotonic()
result, error = run(["hang"] * 5, deadline_s=4)
took = time.monotonic() - started
check("hanging server -> timeout within deadline", error and error.kind == "timeout" and took < 5.0,
      f"({took:.1f} s, {error})")

bad = {"model": "m", "choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]}
result, error = run([(200, bad, {}), (200, bad, {}), (200, bad, {})])
check("broken JSON -> bad_output after 2 tries", error and error.kind == "bad_output" and len(SEEN) == 2, str(error))

result, error = run([(200, {"model": "m", "choices": [{"message": {"refusal": "no"}, "finish_reason": "stop"}]}, {})])
check("refusal not retried", error and error.kind == "refusal" and len(SEEN) == 1, str(error))

os.environ["OPENAI_API_KEY"] = ""
result, error = run([])
check("no key -> no_key, no request", error and error.kind == "no_key" and not SEEN, str(error))

answer = llm.fallback_answer("Keep 30 days for drinks.", "timeout")
check("fallback answer is a question with pending", answer["type"] == "question" and answer["pending"]["original_text"])

server.shutdown()
print(f"\n{'ALL PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
