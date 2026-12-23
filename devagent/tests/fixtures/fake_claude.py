"""Fake `claude` CLI for the runtime tests: no network, no usage.

Called as `fake_claude.py <plan.json> <args...>` through a wrapper script. The plan says what
`auth status` prints (a list, one entry per call, the last repeating) and what each session
does (a list, one entry per session). Every call is appended to `<plan>.calls.jsonl` with its
argv, environment, working directory and stdin.
"""

import json
import os
import signal
import sys
import time
from pathlib import Path

GOOD_AUTH = {
    "loggedIn": True,
    "authMethod": "claude.ai",
    "apiProvider": "firstParty",
    "loginExpiresAt": "2099-01-01T00:00:00.000Z",
    "email": "author@example.invalid",
}


def _init(tools: list[str]) -> dict:
    return {
        "type": "system",
        "subtype": "init",
        "session_id": "S",
        "tools": tools,
        "mcp_servers": [],
        "plugins": [{"name": "cc-plugin-x", "path": "builtin", "source": "cc-plugin-x@builtin"}],
        "permissionMode": "dontAsk",
        "apiKeySource": "none",
    }


def _result(output: object, session_id: str = "S") -> dict:
    return {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": session_id,
        "structured_output": output,
        "usage": {"input_tokens": 3, "output_tokens": 5},
        "total_cost_usd": 0.01,
        "permission_denials": [],
        "api_error_status": None,
    }


def _next(plan: dict, key: str, calls: list[dict], kind: str) -> dict:
    seq = plan.get(key) or [{}]
    n = sum(1 for c in calls if c["kind"] == kind)
    return seq[min(n, len(seq) - 1)]


def main() -> int:
    plan_path = Path(sys.argv[1])
    args = sys.argv[2:]
    plan = json.loads(plan_path.read_text())
    log = plan_path.with_suffix(".calls.jsonl")
    calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    kind = "auth" if args[:2] == ["auth", "status"] else "session"
    stdin = "" if kind == "auth" else sys.stdin.read()
    step = _next(plan, kind, calls, kind)
    settings = None
    if "--settings" in args:
        settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
    with log.open("a") as f:
        f.write(
            json.dumps(
                {
                    "kind": kind,
                    "argv": args,
                    "env": dict(os.environ),
                    "cwd": os.getcwd(),
                    "stdin": stdin,
                    "settings": settings,
                }
            )
            + "\n"
        )
    if kind == "auth":
        if "raw" in step:
            print(step["raw"])
        else:
            print(json.dumps({**GOOD_AUTH, **step.get("set", {})}))
        return int(step.get("exit", 0))

    tools = (
        [t for t in args[args.index("--tools") + 1].split(",") if t] if "--tools" in args else []
    )
    sid = args[args.index("--session-id") + 1] if "--session-id" in args else "resumed"
    if step.get("ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    events = step.get("events")
    if events is None:
        init = {**_init([*tools, "StructuredOutput"]), **step.get("init", {})}
        events = [init]
        if "rate_limit" in step:
            events.append({"type": "rate_limit_event", "rate_limit_info": step["rate_limit"]})
        if not step.get("no_result"):
            events.append({**_result(step.get("output"), sid), **step.get("result", {})})
    if step.get("orphan_pid_file"):  # a child the session leaves running after it exits
        import subprocess

        child = subprocess.Popen(["sleep", "60"])
        Path(step["orphan_pid_file"]).write_text(str(child.pid))
    for e in events:
        print(json.dumps(e) if not isinstance(e, str) else e, flush=True)
        if isinstance(e, dict) and e.get("type") == step.get("stall_after"):
            time.sleep(60)  # only a caller that stops at this event finishes in time
    if step.get("sleep_s"):
        time.sleep(float(step["sleep_s"]))
    return int(step.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
