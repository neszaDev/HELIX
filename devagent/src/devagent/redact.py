"""Secret redaction (ARCHITECTURE §6). Applied before anything reaches SQLite or a log file."""

from __future__ import annotations

import json
import re
from typing import Any

# High-confidence token shapes: also used by the diff gate to refuse a commit.
STRONG: list[re.Pattern[str]] = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
# plain text: a value runs to the next whitespace, so no tail of a secret survives (A1 review 4).
# JSON is redacted structurally (redact_obj / redact_json_text) so it stays parseable.
_VALUE = r"\S+"
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*)([\"']?\s*[=:]\s*[\"']?)" + _VALUE
)
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+" + _VALUE)
_URL_CREDENTIALS = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^/\s:@\"']+:)[^@\s/\"']+@")
_PRIVATE_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)


def redact(text: str) -> str:
    text = _PRIVATE_BLOCK.sub("[REDACTED]", text)
    text = _ASSIGNMENT.sub(r"\1\2[REDACTED]", text)
    text = _BEARER.sub(r"\1 [REDACTED]", text)
    text = _URL_CREDENTIALS.sub(r"\1[REDACTED]@", text)
    for pat in STRONG:
        text = pat.sub("[REDACTED]", text)
    return text


def looks_like_secret(line: str) -> bool:
    return any(p.search(line) for p in STRONG)


_SECRET_KEY = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)")


def redact_obj(obj: Any) -> Any:
    """Redact every string in a JSON-like value; values under credential-like keys go whole."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list | tuple):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, dict):
        return {
            k: "[REDACTED]" if isinstance(v, str) and _SECRET_KEY.search(str(k)) else redact_obj(v)
            for k, v in obj.items()
        }
    return obj


def redact_json_text(text: str) -> str:
    """Redact a JSON document or JSON-lines text structurally; other lines as plain text."""
    try:
        return json.dumps(redact_obj(json.loads(text)), indent=2, sort_keys=True)
    except ValueError:
        pass
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        try:
            red = json.dumps(redact_obj(json.loads(body)), sort_keys=True)
        except ValueError:
            red = redact(body)
        out.append(red + line[len(body) :])
    return "".join(out)
