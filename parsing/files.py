"""Read attached files as text (design §5.1, slice 2).

Each file becomes {"name", "text"} so the model can read it and ground.find_quote can find the quote in it.
The text is kept close to the original on purpose: the quote check compares the model's quote with this text,
so we never paraphrase, summarise or reorder.

- .txt / .md  : decoded as is (utf-8, else latin-1).
- .eml        : stdlib `email`: From, To, Subject, Date, then every text part in order (quoted-printable and
                base64 decoded, HTML stripped to text). Older quoted mails are kept: the rule can sit in any of them.
- .csv        : the header line, then "row N: <the original line>". The original line stays intact so a quote copied
                from the file is still found; "row N" lets the reply point at the row.
- .pdf        : `pypdf`, one "[page N]" marker per page. Without pypdf (not in the image yet, see status/parser.md)
                a small stdlib reader pulls the text out of simple PDFs (Flate streams, Tj/TJ operators).
- anything else: tried as text; binary content counts as unreadable.

read_files() never raises. An unreadable file is returned in `unreadable` with the reason, and parse() asks the
planner about it by name (a question costs at most this rule; a crash costs the rest of the case).
"""

from __future__ import annotations

import csv
import email
import email.policy
import html
import io
import re
import zlib

MAX_CHARS = 60_000      # per file: longer text is cut (and said so in the text) to keep the prompt and search fast


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_binary(raw: bytes) -> bool:
    sample = raw[:4096]
    return b"\x00" in sample or (sample and sum(b < 9 or 13 < b < 32 for b in sample) / len(sample) > 0.1)


def _html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return html.unescape(s)


# ---------------------------------------------------------------- per type

def _read_txt(raw: bytes) -> str:
    if _looks_binary(raw):
        raise ValueError("it is not a text file")
    return _decode(raw)


def _read_eml(raw: bytes) -> str:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    lines = [f"{h}: {msg[h]}" for h in ("From", "To", "Subject", "Date") if msg[h]]
    bodies = []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_maintype() != "text":
            continue
        try:
            body = part.get_content()
        except Exception:  # broken charset: decode the bytes ourselves
            body = _decode(part.get_payload(decode=True) or b"")
        if part.get_content_subtype() == "html":
            if any(p.get_content_type() == "text/plain" for p in msg.walk()):
                continue           # the plain part says the same; HTML would only repeat it
            body = _html_to_text(body)
        bodies.append(body.strip())
    if not bodies:
        raise ValueError("the email has no text")
    return "\n".join(lines) + "\n\n" + "\n\n".join(bodies)


def _read_csv(raw: bytes) -> str:
    text = _decode(raw)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("the table is empty")
    try:
        dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    out = [f"header: {lines[0]}", f"(columns separated by '{sep}')"]
    out += [f"row {i}: {ln}" for i, ln in enumerate(lines[1:], start=1)]
    return "\n".join(out)


def _read_pdf(raw: bytes) -> str:
    if not raw.lstrip().startswith(b"%PDF"):
        raise ValueError("it is not a PDF")
    try:
        import pypdf
    except ImportError:
        pypdf = None
    if pypdf is not None:
        reader = pypdf.PdfReader(io.BytesIO(raw))
        pages = [f"[page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages, start=1)]
    else:
        pages = [_pdf_text_stdlib(raw)]
    text = "\n\n".join(pages)
    if len(re.sub(r"\[page \d+\]|\s", "", text)) < 20:
        raise ValueError("no text could be read from the PDF (it may be a scan)")
    return text


def _pdf_text_stdlib(raw: bytes) -> str:
    """Fallback without pypdf: inflate every stream and collect the strings shown by Tj / TJ / ' / ".
    Good enough for simple generated PDFs (one font, no custom encodings); pypdf is the real reader."""
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        data = m.group(1)
        try:
            data = zlib.decompress(data)
        except zlib.error:
            pass
        if b"BT" not in data:
            continue
        for line in re.finditer(rb"\[(.*?)\]\s*TJ|\((.*?)(?<!\\)\)\s*(?:Tj|'|\")|(T\*|ET|Td|TD)", data, re.S):
            if line.group(3):
                chunks.append("\n")
                continue
            body = line.group(1) if line.group(1) is not None else b"(" + line.group(2) + b")"
            for s in re.findall(rb"\(((?:\\.|[^\\)])*)\)", body, re.S):
                s = re.sub(rb"\\([nrtbf()\\])", lambda x: {b"n": b"\n", b"r": b"", b"t": b"\t", b"b": b"",
                                                         b"f": b""}.get(x.group(1), x.group(1)), s)
                s = re.sub(rb"\\(\d{1,3})", lambda x: bytes([int(x.group(1), 8) & 255]), s)
                chunks.append(s.decode("latin-1"))
    text = re.sub(r"[ \t]+", " ", "".join(chunks))
    return re.sub(r"\n\s*\n+", "\n", text).strip()


_READERS = {"txt": _read_txt, "md": _read_txt, "text": _read_txt, "eml": _read_eml, "csv": _read_csv,
            "tsv": _read_csv, "pdf": _read_pdf}


def _sniff(name: str, raw: bytes):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in _READERS:
        return _READERS[ext]
    if raw.lstrip().startswith(b"%PDF"):
        return _read_pdf
    head = raw[:2000].lower()
    if re.search(rb"^(from|subject|received|mime-version):", head, re.M):
        return _read_eml
    return _read_txt


def read_file(name: str, content) -> str:
    """Text of one file. Raises ValueError with a plain reason when it can't be read."""
    if isinstance(content, str):
        raw = content.encode("utf-8")
    elif isinstance(content, (bytes, bytearray)):
        raw = bytes(content)
    else:
        raise ValueError("the file arrived without content")
    if not raw.strip():
        raise ValueError("the file is empty")
    text = _sniff(name, raw)(raw).replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n[... cut: the file is longer than {MAX_CHARS} characters]"
    return text


def read_files(files: list[dict]) -> tuple[dict[str, str], list[dict]]:
    """({file name: text}, [{"name", "reason"}] for the files that could not be read). Never raises."""
    texts, unreadable = {}, []
    for i, f in enumerate(files or []):
        name = str((f or {}).get("name") or f"file {i + 1}")
        if name == "message":
            name = "message (file)"   # "message" is the key of the planner's own text in `sources`
        try:
            texts[name] = read_file(name, (f or {}).get("content"))
        except Exception as error:  # any parser library error: ask about the file, never crash
            unreadable.append({"name": name, "reason": str(error) or type(error).__name__})
    return texts, unreadable
