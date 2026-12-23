"""Secret redaction (ARCHITECTURE §6). Applied before anything reaches SQLite or a log file."""

from __future__ import annotations

import re

# High-confidence token shapes: also used by the diff gate to refuse a commit.
STRONG: list[re.Pattern[str]] = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*)(\s*[=:]\s*)\S+"
)
_BEARER = re.compile(r"(?i)\b(Bearer)\s+\S+")
_PRIVATE_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)


def redact(text: str) -> str:
    text = _PRIVATE_BLOCK.sub("[REDACTED]", text)
    text = _ASSIGNMENT.sub(r"\1\2[REDACTED]", text)
    text = _BEARER.sub(r"\1 [REDACTED]", text)
    for pat in STRONG:
        text = pat.sub("[REDACTED]", text)
    return text


def looks_like_secret(line: str) -> bool:
    return any(p.search(line) for p in STRONG)
