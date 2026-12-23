"""Command line: `python -m devagent [--repo R] [--config C] <command>`.

Exit codes: 0 run COMPLETED, PAUSED or AWAITING_APPROVAL (clean halt); 3 BLOCKED;
1 FAILED; 2 refused (bad usage, lock held, runtime not available).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from devagent.config import Config, ConfigError, load_config
from devagent.hook import pretooluse
from devagent.orchestrator import Orchestrator
from devagent.recovery import LockHeld, acquire_lock, lock_status, reconcile, release, resume
from devagent.runtime.base import Runtime
from devagent.runtime.claude import ClaudeCodeRuntime
from devagent.runtime.mock import MockRuntime
from devagent.sandbox import SandboxError, build
from devagent.states import TERMINAL, State
from devagent.store import Store
from devagent.tasks import discover, enqueue
from devagent.workspace import Workspaces

_EXIT = {
    State.COMPLETED: 0,
    State.PAUSED: 0,
    State.AWAITING_APPROVAL: 0,
    State.BLOCKED: 3,
    State.FAILED: 1,
}


class Refused(Exception):
    pass


def _repo(args: argparse.Namespace) -> Path:
    if args.repo:
        return Path(args.repo).resolve()
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False
    )
    if out.returncode != 0:
        raise Refused("not inside a git repository; pass --repo")
    return Path(out.stdout.strip())


def _config(args: argparse.Namespace) -> Config:
    repo = _repo(args)
    return load_config(
        Path(args.config) if args.config else repo / "devagent" / "config.toml", repo=repo
    )


def _setup(args: argparse.Namespace) -> tuple[Config, Store, Workspaces]:
    cfg = _config(args)
    return cfg, Store.open(cfg.state_dir / "state.db"), Workspaces(cfg.repo, cfg.worktree_root)


def _runtime(kind: str, script: str | None, cfg: Config, claude_bin: str | None) -> Runtime:
    if kind == "claude":
        rt = ClaudeCodeRuntime(cfg.state_dir / "state.db", claude_bin or "claude")
        why = rt.auth_preflight(time.time() + cfg.limits.session_timeout_s)
        if why:  # AD-04: no session, and no run, without a usable subscription login
            raise Refused(f"the claude login is not usable: {why}")
        return rt
    if not script:
        raise Refused("the mock runtime needs --script")
    return MockRuntime.from_file(Path(script))


def _drive(cfg: Config, store: Store, ws: Workspaces, runtime: Runtime, run_id: str) -> int:
    final = Orchestrator(store, runtime, ws, cfg).run(run_id)
    row = store.get_run(run_id)
    print(f"run {run_id[:8]} {final}" + (f": {row['halt_reason']}" if row["halt_reason"] else ""))
    return _EXIT.get(final, 1)


def _pick_run(store: Store, run_id: str | None) -> Any:
    if run_id:
        return store.get_run(run_id)
    row = store.latest_run()
    if row is None:
        raise Refused("no run exists")
    return row


def cmd_start(args: argparse.Namespace) -> int:
    runtime = _runtime(args.runtime, args.script, _config(args), args.claude_bin)  # before state
    cfg, store, ws = _setup(args)
    lock = acquire_lock(cfg.state_dir / "run.lock")
    try:
        latest = store.latest_run()
        if latest is not None and State(latest["state"]) not in TERMINAL:
            raise Refused(f"run {latest['id'][:8]} is {latest['state']}; use `devagent resume`")
        base = args.base or cfg.base_branch
        run_id = store.create_run(
            base,
            args.runtime,
            {
                "limits": asdict(cfg.limits),
                "script": str(Path(args.script).resolve()) if args.script else None,
                "claude_bin": args.claude_bin,
            },
        )
        store.set_state(run_id, State.ORIENT, "start")
        return _drive(cfg, store, ws, runtime, run_id)
    finally:
        release(lock)


def cmd_resume(args: argparse.Namespace) -> int:
    cfg, store, ws = _setup(args)
    lock = acquire_lock(cfg.state_dir / "run.lock")
    try:
        run = _pick_run(store, args.run_id)
        if State(run["state"]) in TERMINAL:
            raise Refused(f"run {run['id'][:8]} is already {run['state']}")
        conf = json.loads(run["config_json"])
        runtime = _runtime(run["runtime"], conf.get("script"), cfg, conf.get("claude_bin"))
        if lock.took_over_stale:
            store.audit(
                "orchestrator", "recovery", {"stale_lock_pid": lock.previous_pid}, run_id=run["id"]
            )
        report = reconcile(store, run["id"], ws)
        for note in report.notes:
            print(f"reconcile: {note}")
        resume(store, run["id"], report)
        return _drive(cfg, store, ws, runtime, run["id"])
    finally:
        release(lock)


def cmd_stop(args: argparse.Namespace) -> int:
    _, store, _ = _setup(args)
    run = _pick_run(store, args.run_id)
    if State(run["state"]) in TERMINAL:
        raise Refused(f"run {run['id'][:8]} is already {run['state']}")
    store.update_run(run["id"], stop_requested=1)
    store.audit("human", "stop_requested", {}, run_id=run["id"])
    print(f"stop requested for run {run['id'][:8]}; it pauses after the current step")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg, store, _ = _setup(args)
    run = store.latest_run()
    chain = store.verify_audit_chain()
    info: dict[str, Any] = {
        "run": None
        if run is None
        else {
            k: run[k]
            for k in (
                "id",
                "state",
                "resume_state",
                "halt_reason",
                "base_branch",
                "runtime",
                "current_task_id",
                "stop_requested",
            )
        },
        "tasks": store.task_counts(),
        "pending_approvals": [
            {"id": a["id"], "task_id": a["task_id"], "action": a["action"]}
            for a in store.pending_approvals()
        ],
        "lock": lock_status(cfg.state_dir / "run.lock"),
        "limits": asdict(cfg.limits),
        "audit_chain": {"ok": chain.ok, "rows": chain.rows, "reason": chain.reason},
    }
    if args.json:
        print(json.dumps(info, indent=2, default=str))
    else:
        r = info["run"] or {}
        print(
            f"run: {r.get('id', '-')} {r.get('state', '-')}"
            + (f" (resume at {r['resume_state']})" if r.get("resume_state") else "")
        )
        if r.get("halt_reason"):
            print(f"reason: {r['halt_reason']}")
        print(f"tasks: {info['tasks']}")
        for a in info["pending_approvals"]:
            print(f"approval pending: {a['id']} ({a['action']})")
        print(f"lock: {info['lock']}  audit chain: {'ok' if chain.ok else chain.reason}")
        print("limits: " + ", ".join(f"{k}={v}" for k, v in info["limits"].items()))
    return 0 if chain.ok else 3


def cmd_decide(args: argparse.Namespace) -> int:
    _, store, _ = _setup(args)
    try:
        store.decide_approval(
            args.approval_id, approve=args.cmd == "approve", by="human", note=args.note or ""
        )
    except (KeyError, ValueError) as e:
        raise Refused(str(e)) from e
    print(
        f"approval {args.approval_id[:8]} {'APPROVED' if args.cmd == 'approve' else 'REJECTED'};"
        " run `devagent resume` to continue"
    )
    return 0


def cmd_task_add(args: argparse.Namespace) -> int:
    _, store, _ = _setup(args)
    print(store.add_task(args.title, args.body or "", priority=args.priority))
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    cfg, store, ws = _setup(args)
    found, excluded = discover(ws, cfg.discovery_ref)
    known = {
        c.dedupe_key
        for c in found
        if store.db.execute("select 1 from tasks where dedupe_key=?", (c.dedupe_key,)).fetchone()
    }
    new = [c for c in found if c.dedupe_key not in known]
    if not args.dry_run:
        enqueue(store, found, excluded)
    if args.json:
        print(
            json.dumps(
                {
                    "new": [asdict(c) for c in new],
                    "existing": [c.title for c in found if c.dedupe_key in known],
                    "excluded": [asdict(c) for c in excluded],
                    "dry_run": args.dry_run,
                },
                indent=2,
            )
        )
        return 0
    verb = "would queue" if args.dry_run else "queued"
    print(f"{verb} {len(new)} new task(s); {len(known)} already known; {len(excluded)} excluded")
    for c in new:
        print(f"+ [{c.priority}] {c.title}")
    for c in excluded:
        print(f"x NEVER tier, not queued: {c.title}")
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    _, store, ws = _setup(args)
    run = _pick_run(store, args.run_id)
    report = reconcile(store, run["id"], ws, dry_run=True)
    print(f"stored state {report.state}; would resume at {report.target}")
    for note in report.notes:
        print(f"- {note}")
    return 0


def cmd_sandbox_build(args: argparse.Namespace) -> int:
    cfg, store, _ = _setup(args)
    log = cfg.state_dir / "sandbox-build.log"
    try:
        image = build(cfg, log)
    except SandboxError as e:
        raise Refused(str(e)) from e
    store.audit("operator", "sandbox_build", {"image": image, "ref": cfg.base_branch})
    print(image)
    return 0


def cmd_hook(args: argparse.Namespace) -> int:
    try:
        store = Store.open(Path(args.db))
        code, msg = pretooluse(sys.stdin.read(), Path(args.worktree), store, args.task)
    except Exception as e:  # any failure denies the tool call: exit 2 blocks (review I2)
        code, msg = 2, f"devagent hook error, denying: {type(e).__name__}: {e}"
    if msg:
        print(msg, file=sys.stderr)
    return code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="devagent", description=__doc__.splitlines()[0])
    p.add_argument("--repo", help="repository root (default: git toplevel of the cwd)")
    p.add_argument("--config", help="config file (default: <repo>/devagent/config.toml)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start", help="start a new run")
    s.add_argument("--runtime", choices=["mock", "claude"], required=True)
    s.add_argument("--script", help="mock runtime script (JSON)")
    s.add_argument(
        "--claude-bin", help="claude executable for the claude runtime (default: claude)"
    )
    s.add_argument("--base", help="base branch (default from config)")
    s.set_defaults(func=cmd_start)
    for name, func, hlp in (
        ("resume", cmd_resume, "reconcile and continue a halted run"),
        ("stop", cmd_stop, "ask the running loop to pause"),
        ("reconcile", cmd_reconcile, "show what resume would do"),
    ):
        c = sub.add_parser(name, help=hlp)
        c.add_argument("run_id", nargs="?")
        c.set_defaults(func=func)
    st = sub.add_parser("status", help="show the latest run")
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_status)
    for name in ("approve", "reject"):
        d = sub.add_parser(name, help=f"{name} a pending approval")
        d.add_argument("approval_id")
        d.add_argument("--note")
        d.set_defaults(func=cmd_decide)
    task = sub.add_parser("task", help="manage the task queue").add_subparsers(
        dest="task_cmd", required=True
    )
    ta = task.add_parser("add")
    ta.add_argument("--title", required=True)
    ta.add_argument("--body")
    ta.add_argument("--priority", type=int, default=100)
    ta.set_defaults(func=cmd_task_add)
    dis = sub.add_parser("discover", help="queue open work found on the base branch")
    dis.add_argument("--dry-run", action="store_true")
    dis.add_argument("--json", action="store_true")
    dis.set_defaults(func=cmd_discover)
    sb = sub.add_parser("sandbox", help="the verification container (§15)").add_subparsers(
        dest="sandbox_cmd", required=True
    )
    sbb = sb.add_parser("build", help="build the gate image from the base branch's manifests")
    sbb.set_defaults(func=cmd_sandbox_build)
    hook = sub.add_parser("hook", help="Claude Code hook entry points").add_subparsers(
        dest="hook_cmd", required=True
    )
    pre = hook.add_parser("pretooluse")
    pre.add_argument("--worktree", required=True)
    pre.add_argument("--db", required=True)
    pre.add_argument("--task", required=True)
    pre.set_defaults(func=cmd_hook)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (Refused, LockHeld, ConfigError) as e:
        print(f"devagent: {e}", file=sys.stderr)
        return 2
