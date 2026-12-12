"""OpenAI access for the whole service: one config place and one small client with retry, backoff and deadline.

Why this file exists (INTERFACE.md section 1, KIT_README.md "Models and Hosting"):
- "Use only OpenAI models, and read the key only from this variable": the key is read from OPENAI_API_KEY at
  call time and nowhere else; it is never logged, stored or written to disk.
- "We tell you at the start which OpenAI models you may use": the model names live in MODELS below and can be
  overridden with environment variables, so the allowed names go in one place (or in the Dockerfile's ENV) and
  no prompt or parser code has to change.
- One failed call zeroes the rest of a case: every problem here becomes an LLMError, which the caller turns
  into a safe answer (fallback_answer() gives one). Nothing here can hang past its deadline.

Stdlib only (urllib), like the rest of the service: no new dependency in the image.

Use from the parser:

    from service import llm                      # or `import llm` when service/ is on sys.path
    try:
        result = llm.chat_json(messages, schema=PARSE_SCHEMA, deadline_s=90)
        data = result.data                       # the parsed JSON object
    except llm.LLMError as error:
        return llm.fallback_answer(text, str(error))

`schema` takes the wrapper form of shared/schema/parse_result.openai.json ({"name", "strict", "schema"}).
"""

from __future__ import annotations

import json
import os
import random
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

# ---------------------------------------------------------------- config (the one place for model names)
# Chosen by Iram (2026-12-12): GPT-6.2 Astra main, GPT-6.2 Sol backup (newest, 2026-11-17). If the organisers allow other models, change them here or set the environment
# variables (e.g. ENV OPENAI_MODEL=... in the Dockerfile); nothing else in the repo names a model.
MODELS = {
    # main model for parsing rules (structured output)
    "parse": os.environ.get("OPENAI_MODEL", "gpt-6.2-astra"),
    # tried, in order, when the main model is refused as unknown or not allowed (404 / model_not_found),
    # or after it failed twice with a rate limit, server error or timeout
    "fallbacks": [m.strip() for m in os.environ.get("OPENAI_MODEL_FALLBACKS", "gpt-6.2-sol").split(",") if m.strip()],
}
BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")  # only tests change it
REASONING_EFFORT = os.environ.get("OPENAI_REASONING_EFFORT", "")  # gpt-6: low|medium|high|xhigh|max; "" = model default
DEFAULT_DEADLINE_S = float(os.environ.get("LLM_DEADLINE_S", "90"))     # whole chat_json() call, retries included
ATTEMPT_TIMEOUT_S = float(os.environ.get("LLM_ATTEMPT_TIMEOUT_S", "60"))  # one HTTP request
MAX_ATTEMPTS = int(os.environ.get("LLM_MAX_ATTEMPTS", "5"))
MAX_BACKOFF_S = 20.0

# Status codes worth another try: timeouts, rate limits, server trouble. 400/401/403 never get better.
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}

# A 429 can also mean the money is gone: the account's quota, or a spend limit set on the key or project.
# That never gets better within a call, so it fails at once like a bad key (live 2026-12-12, a 429 "Your API
# key has reached its configured spend limit" was retried for ~32 s per call). OpenAI does not always put the
# same code on it, so the code, the type and the message text are all checked; a plain "Rate limit reached
# for requests per min" matches none of these and is still retried.
QUOTA_CODES = {"insufficient_quota", "billing_hard_limit_reached", "billing_not_active", "spend_limit_reached",
               "budget_exceeded", "quota_exceeded"}
QUOTA_WORDS = ("spend limit", "spending limit", "quota", "billing", "budget", "credit balance")


class LLMError(Exception):
    """Any failure of a model call. `kind` says which: no_key, auth, bad_request, model, quota, rate_limit,
    timeout, network, server, refusal, bad_output."""

    def __init__(self, kind: str, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind


@dataclass
class LLMResult:
    data: object                 # the parsed JSON answer
    text: str                    # the raw text the model returned
    model: str                   # the model that answered
    attempts: int
    seconds: float
    usage: dict = field(default_factory=dict)


def has_key() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def model_order(model: str | None = None) -> list[str]:
    """The models to try, in order: the one asked for, then the backups, then the main model.
    The parser's helper checks ask for the backup model by name (parsing/timeagent.py, groups.py, ...); the main
    model at the end means they still get an answer when that backup is refused or keeps failing."""
    first = model or MODELS["parse"]
    order = [first] + [m for m in MODELS["fallbacks"] if m != first]
    return order + ([MODELS["parse"]] if MODELS["parse"] not in order else [])


def fallback_answer(text: str, reason: str = "") -> dict:
    """A valid ParseResult (CONTRACT.md section 3) for when the model could not be used.

    A `question` costs at most this rule (a failed call costs the whole rest of the case), and keeping the
    message in `pending` lets "Apply the rule exactly as I wrote it." be parsed on the next turn."""
    return {
        "type": "question",
        "text": "I could not process this rule just now. Could you repeat it, or say it in other words?",
        "ops": [],
        "cause": {"kind": "ambiguous", "detail": f"model unavailable: {reason}"[:200]},
        "pending": {"original_text": text, "question": "repeat the rule", "draft_ops": []},
    }


# ---------------------------------------------------------------- the client

def chat_json(messages: list[dict], schema: dict | None = None, model: str | None = None,
              deadline_s: float | None = None, max_output_tokens: int | None = None) -> LLMResult:
    """Send a Chat Completions request and return the answer parsed as JSON.

    schema:   {"name", "strict", "schema"} → structured output that must match it; None → any JSON object.
    deadline: total seconds for all attempts; never exceeded by more than a second.
    Raises LLMError; never anything else.
    """
    started = time.monotonic()
    deadline = started + (deadline_s if deadline_s is not None else DEFAULT_DEADLINE_S)
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise LLMError("no_key", "OPENAI_API_KEY is not set")

    models = model_order(model)
    attempts = 0
    last: LLMError | None = None
    while attempts < MAX_ATTEMPTS and models:
        remaining = deadline - time.monotonic()
        if remaining < 1.0:
            break
        attempts += 1
        current = models[0]
        body = _request_body(current, messages, schema, max_output_tokens)
        try:
            payload = _post(f"{BASE_URL}/chat/completions", body, key, min(ATTEMPT_TIMEOUT_S, remaining))
            text, data = _extract(payload)
            return LLMResult(data=data, text=text, model=payload.get("model", current), attempts=attempts,
                             seconds=round(time.monotonic() - started, 2), usage=payload.get("usage") or {})
        except _Retry as retry:
            last = retry.error
            if retry.error.kind == "model":       # this model is not allowed: go to the next one at once
                models.pop(0)
                continue
            if retry.error.kind == "bad_output" and attempts >= 2:
                break                             # the same prompt twice gave no JSON: stop spending time
            if retry.error.kind in ("rate_limit", "server", "timeout") and attempts >= 2 and len(models) > 1:
                models.pop(0)                     # main model failed twice: the backup has its own rate limit
            wait = retry.wait if retry.wait is not None else min(MAX_BACKOFF_S, 2 ** (attempts - 1))
            wait = wait * (0.8 + 0.4 * random.random())   # jitter, so parallel callers don't retry in step
            if time.monotonic() + wait > deadline - 1.0:
                break
            time.sleep(wait)
        except LLMError as error:                 # not worth retrying (auth, bad request, quota, refusal)
            raise error
    if last is None:
        last = LLMError("timeout", "no time left for a model call")
    if last.kind in ("rate_limit", "server", "network") and time.monotonic() >= deadline - 1.0:
        last = LLMError("timeout", f"deadline reached after {attempts} attempts ({last})")
    raise last


class _Retry(Exception):
    def __init__(self, error: LLMError, wait: float | None = None):
        super().__init__(str(error))
        self.error, self.wait = error, wait


def _request_body(model: str, messages: list[dict], schema: dict | None, max_output_tokens: int | None) -> dict:
    body = {"model": model, "messages": messages}
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": schema}
    else:
        body["response_format"] = {"type": "json_object"}
    if REASONING_EFFORT:
        body["reasoning_effort"] = REASONING_EFFORT
    if max_output_tokens:
        body["max_completion_tokens"] = max_output_tokens
    return body


def _post(url: str, body: dict, key: str, timeout: float) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise _http_error(error) from None
    except (socket.timeout, TimeoutError):
        raise _Retry(LLMError("timeout", f"no answer within {timeout:.0f} s")) from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            raise _Retry(LLMError("timeout", f"no answer within {timeout:.0f} s")) from None
        raise _Retry(LLMError("network", str(error.reason)[:200])) from None
    except (ValueError, OSError) as error:        # broken JSON body, connection reset
        raise _Retry(LLMError("network", f"{type(error).__name__}: {str(error)[:200]}")) from None


def _http_error(error: urllib.error.HTTPError) -> Exception:
    try:
        detail = json.loads(error.read().decode()).get("error") or {}
    except Exception:  # noqa: BLE001
        detail = {}
    code = str(detail.get("code") or detail.get("type") or "")
    message = str(detail.get("message") or error.reason)[:300]
    status = error.code
    if status in (400, 402, 403, 429) and _is_out_of_money(detail):
        return LLMError("quota", f"{status} {message}")
    if status in (401, 403):
        return LLMError("auth", f"{status} {message}")
    if status == 404 or code == "model_not_found" or (status == 400 and "model" in code):
        return _Retry(LLMError("model", f"{status} {message}"))
    if status in RETRY_STATUS:
        kind = "rate_limit" if status == 429 else "server"
        return _Retry(LLMError(kind, f"{status} {message}"), _retry_after(error))
    return LLMError("bad_request", f"{status} {message}")


def _is_out_of_money(detail: dict) -> bool:
    """True when the error says the quota or a spend limit is used up (see QUOTA_CODES above)."""
    codes = {str(detail.get(k) or "").lower() for k in ("code", "type")}
    text = str(detail.get("message") or "").lower()
    return bool(codes & QUOTA_CODES) or any(word in text for word in QUOTA_WORDS)


def _retry_after(error: urllib.error.HTTPError) -> float | None:
    for header in ("retry-after-ms", "retry-after"):
        value = error.headers.get(header) if error.headers else None
        try:
            seconds = float(value) / (1000 if header.endswith("ms") else 1)
            return max(0.0, min(MAX_BACKOFF_S, seconds))
        except (TypeError, ValueError):
            continue
    return None


def _extract(payload: dict) -> tuple[str, object]:
    try:
        message = payload["choices"][0]["message"]
        finish = payload["choices"][0].get("finish_reason")
    except (KeyError, IndexError, TypeError):
        raise _Retry(LLMError("bad_output", "the answer has no choices")) from None
    if message.get("refusal"):
        raise LLMError("refusal", str(message["refusal"])[:200])
    text = message.get("content") or ""
    if finish == "length":
        raise _Retry(LLMError("bad_output", "the answer was cut off (max tokens)"))
    try:
        return text, json.loads(text)
    except ValueError:
        raise _Retry(LLMError("bad_output", f"the answer is not JSON: {text[:80]!r}")) from None


if __name__ == "__main__":
    # python service/llm.py   → one tiny real call with the configured models (needs OPENAI_API_KEY).
    # Used by eval/freeze_check.py to prove the key and the model names work before the code freeze.
    print(f"models tried in order: {model_order()}  base: {BASE_URL}")
    try:
        answer = chat_json([{"role": "user", "content": 'Reply with the JSON object {"ok": true}.'}], deadline_s=60)
        print(f"ok: {answer.model} answered {answer.data} in {answer.seconds} s ({answer.attempts} attempt(s))")
    except LLMError as failure:
        print(f"FAILED: {failure}")
        raise SystemExit(1)
