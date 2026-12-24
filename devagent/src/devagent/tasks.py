"""Task discovery (A1, ARCHITECTURE §2 "Open work"). Reads the base branch tree only.

Discovery never changes requirements; it only proposes queue rows. NEVER-tier items
(deploy, provision, DNS, payment, push) are excluded and reported, never queued.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from devagent.policy import is_env_file, never_text
from devagent.store import Store
from devagent.workspace import Workspaces

PROGRESS = "docs/PROGRESS.md"
BRIEF = "docs/AGENT_LOOP_BRIEF.md"
SHORTCUT_PATHS = ["api/app", "src"]
_QUOTA = re.compile(r"(?i)\bgroq\b|real[- ]model|--suite\b")
_PRIORITY = {"dod": 10, "shortcut": 30, "deferred_minor": 50, "next_action": 90}
_VERIFY = (
    "This item may be stale: verify it against the code first. If it is already fixed,"
    " return blocked_reason saying so, with the evidence."
)


@dataclass(frozen=True)
class Candidate:
    source: str
    source_ref: str | None
    title: str
    body: str
    priority: int
    dedupe_key: str


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _make(source: str, ref: str | None, text: str, key_text: str, body: str) -> Candidate:
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    title = text if len(text) <= 120 else text[:117].rstrip() + "..."
    prio = 95 if _QUOTA.search(text) else _PRIORITY[source]
    key = hashlib.sha256(f"{source}\x1f{_norm(key_text)}".encode()).hexdigest()[:24]
    return Candidate(source, ref, title, f"{text}\n\n{body}".strip(), prio, key)


def _section(doc: str, heading_prefix: str) -> str:
    m = re.search(rf"^## {re.escape(heading_prefix)}.*?$(.*?)(?=^## |\Z)", doc, re.M | re.S)
    return m.group(1) if m else ""


def _block(section: str, label: str) -> list[str]:
    """Lines of the paragraph that starts with **<label>...** up to the next bold label."""
    m = re.search(rf"^\*\*{re.escape(label)}.*?$(.*?)(?=^\*\*|\Z)", section, re.M | re.S)
    return m.group(1).splitlines() if m else []


def _from_progress(text: str) -> list[Candidate]:
    dod = _section(text, "Definition of Done")
    return [
        _make("dod", PROGRESS, m.group(1), m.group(1), "Open Definition of Done item.")
        for m in re.finditer(r"^- \[ \] (.+)$", dod, re.M)
    ]


def _split_top(text: str) -> list[str]:
    """Split on ';' outside parentheses: "a; b (c; d)" -> ["a", " b (c; d)"]."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += (ch == "(") - (ch == ")")
        if ch == ";" and depth <= 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [*parts, cur]


def _from_brief(text: str) -> list[Candidate]:
    sec = _section(text, "9.")
    out: list[Candidate] = []
    for line in _block(sec, "Next actions"):
        m = re.match(r"^\d+\.\s+(.+)$", line.strip())
        if m:
            first = re.split(r"(?<=[.)])\s", m.group(1), maxsplit=1)[0]
            out.append(_make("next_action", BRIEF, first, m.group(1), m.group(1)))
    for line in _block(sec, "Deferred minors"):
        m = re.match(r"^- (.+?): (.+)$", line.strip())
        if not m or m.group(1).startswith("Code shortcuts"):
            continue  # shortcuts are discovered from the code itself
        area = m.group(1)
        for item in _split_top(m.group(2)):
            item = item.strip().rstrip(".")
            if item:
                out.append(_make("deferred_minor", BRIEF, f"{area}: {item}", item, _VERIFY))
    return out


def _from_shortcuts(ws: Workspaces, base: str) -> list[Candidate]:
    out = []
    for hit in ws.grep_at(base, "shortcut:", SHORTCUT_PATHS, "-n", "-F"):
        path, line, text = hit.split(":", 2)
        note = text.split("shortcut:", 1)[1].strip().rstrip("*/}").strip()
        out.append(
            _make(
                "shortcut",
                f"{path}:{line}",
                f"Shortcut in {path}: {note}",
                f"{path} {note}",
                f"Code comment at {path}:{line}. {_VERIFY}",
            )
        )
    return out


def discover(ws: Workspaces, base: str) -> tuple[list[Candidate], list[Candidate]]:
    """Return (queueable, excluded) candidates found on `base`, deduplicated, in order."""
    found: list[Candidate] = []
    progress = ws.read_at(base, PROGRESS)
    if progress:
        found += _from_progress(progress)
    found += _from_shortcuts(ws, base)
    brief = ws.read_at(base, BRIEF)
    if brief:
        found += _from_brief(brief)
    seen: set[str] = set()
    keep: list[Candidate] = []
    excluded: list[Candidate] = []
    for c in found:
        if c.dedupe_key in seen or (c.source_ref and is_env_file(c.source_ref.split(":")[0])):
            continue
        seen.add(c.dedupe_key)
        # the title is cut to 120 characters; judge the full text (A1 review 5)
        (excluded if never_text(f"{c.title} {c.body}") else keep).append(c)
    return keep, excluded


def enqueue(
    store: Store, candidates: list[Candidate], excluded: list[Candidate] | None = None
) -> tuple[int, int]:
    """Queue new candidates; return (added, already_known). One audit event per call."""
    added = existing = 0
    with store.tx():
        for c in candidates:
            if store.db.execute(
                "select 1 from tasks where dedupe_key=?", (c.dedupe_key,)
            ).fetchone():
                existing += 1
                continue
            store.add_task(c.title, c.body, c.source, c.source_ref, c.priority, c.dedupe_key)
            added += 1
        store.audit(
            "orchestrator",
            "discover",
            {
                "added": added,
                "existing": existing,
                "excluded": len(excluded or []),
                "excluded_titles": [c.title for c in excluded or []],
            },
        )
    return added, existing


_STOP = frozenset(
    "about after again against before being could every first found other should shortcut"
    " still their there these those under until where which while would without".split()
)


FILE_CHARS = 8000


def planner_context(ws: Workspaces, base: str, task: dict[str, str | None]) -> dict[str, object]:
    """What the Planner reads besides the task (ARCHITECTURE §8): the rules and likely files."""
    ref = task.get("source_ref") or ""
    files: list[str] = []
    ref_file = ref.split(":")[0] if ":" in ref else ""
    if ref_file and not is_env_file(ref_file):
        files.append(ref_file)
    words = {w for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{4,}", task.get("title") or "")}
    for word in sorted(words - _STOP, key=lambda w: (-len(w), w))[:5]:
        for path in ws.grep_at(base, word, ["api", "src", "tests", "docs"], "-l", "-i", "-F"):
            if path not in files:
                files.append(path)
    return {
        "claude_md": ws.read_at(base, ".claude/CLAUDE.md") or "",
        "source": task.get("source"),
        "source_ref": task.get("source_ref"),
        "candidate_files": files[:20],
        # D16: the Planner has no file tools, so it reads these instead (base branch, capped)
        "file_contents": {
            f: text[:FILE_CHARS] for f in files[:20] if (text := ws.read_at(base, f)) is not None
        },
    }


__all__ = ["Candidate", "discover", "enqueue", "planner_context"]
