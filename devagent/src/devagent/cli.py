"""Command line: `python -m devagent [--repo R] [--config C] <command>`.

Exit codes: 0 run COMPLETED, PAUSED or AWAITING_APPROVAL (clean halt); 3 BLOCKED;
1 FAILED; 2 refused (bad usage, lock held, runtime not available).
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import date, datetime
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
from devagent.tasks import Candidate, discover, enqueue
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


def _refuse_live_run(store: Store) -> None:
    latest = store.latest_run()
    if latest is not None and State(latest["state"]) not in TERMINAL:
        raise Refused(f"run {latest['id'][:8]} is {latest['state']}; use `devagent resume`")


def _start_run(
    args: argparse.Namespace, cfg: Config, store: Store, ws: Workspaces, runtime: Runtime
) -> tuple[int, str]:
    lock = acquire_lock(cfg.state_dir / "run.lock")
    try:
        _refuse_live_run(store)
        run_id = store.create_run(
            getattr(args, "base", None) or cfg.base_branch,
            args.runtime,
            {
                "limits": asdict(cfg.limits),
                "script": str(Path(args.script).resolve()) if args.script else None,
                "claude_bin": args.claude_bin,
            },
        )
        store.set_state(run_id, State.ORIENT, "start")
        return _drive(cfg, store, ws, runtime, run_id), run_id
    finally:
        release(lock)


def cmd_start(args: argparse.Namespace) -> int:
    runtime = _runtime(args.runtime, args.script, _config(args), args.claude_bin)  # before state
    cfg, store, ws = _setup(args)
    return _start_run(args, cfg, store, ws, runtime)[0]


def _loop_stop(store: Store, reason: str, runs: int, code: int) -> int:
    store.audit("operator", "loop_stop", {"reason": reason, "runs": runs})
    print(f"loop: stopped after {runs} run(s): {reason}")
    return code


def cmd_loop(args: argparse.Namespace) -> int:
    """Bounded runs, one after another (A3). Stops at the first boundary; never waits."""
    runtime = _runtime(args.runtime, args.script, _config(args), args.claude_bin)  # before state
    cfg, store, ws = _setup(args)
    code = 0
    for runs in range(args.max_runs):
        try:
            _refuse_live_run(store)  # a PAUSED or BLOCKED run is resumed by a human
            if not store.verify_audit_chain().ok:
                raise Refused("audit integrity check failed; see `devagent status`")
            if not ws.repo_clean():  # never stashed, reset or committed: a human decides
                raise Refused("main checkout has uncommitted changes to tracked files")
        except Refused as e:  # every stop is audited (A3 L5)
            _loop_stop(store, str(e), runs, 2)
            raise
        if not args.no_discover:
            try:
                found, excluded = _discover(ws, cfg.discovery_ref)
            except Refused as e:
                _loop_stop(store, str(e), runs, 2)
                raise
            enqueue(store, found, excluded)
        if store.next_pending_task() is None:
            return _loop_stop(store, "no pending tasks", runs, code)
        code, run_id = _start_run(args, cfg, store, ws, runtime)
        state = store.get_run(run_id)["state"]
        if state != State.COMPLETED:
            return _loop_stop(store, f"run ended {state}", runs + 1, code)
    return _loop_stop(store, f"max runs reached ({args.max_runs})", args.max_runs, code)


def _cutoff(value: str) -> float:
    try:
        return datetime.combine(date.fromisoformat(value), datetime.min.time()).timestamp()
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {value!r}") from e


def _max_runs(value: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= MAX_RUNS:
        raise argparse.ArgumentTypeError(f"--max-runs must be 1..{MAX_RUNS}")
    return int(value)


def cmd_prune(args: argparse.Namespace) -> int:
    """Delete artifact files older than --before (dry run unless --apply). Never database
    rows, the audit log, worktrees or branches; never a live run's artifacts (R7, A3)."""
    cfg = _config(args)
    if args.before > time.time():  # a future date would take today's live evidence (A3 M2)
        raise Refused("--before must not be in the future")
    root = cfg.state_dir / "artifacts"
    if root.is_symlink():
        raise Refused(f"{root} is a symlink; refusing to prune")
    if not (cfg.state_dir / "state.db").exists():  # nothing devagent made: create nothing (L7)
        print("prune: no devagent state; nothing to prune")
        return 0
    lock = acquire_lock(cfg.state_dir / "run.lock")  # never while a run writes artifacts (M2)
    try:
        return _prune(args, cfg, root)
    finally:
        release(lock)


def _prune(args: argparse.Namespace, cfg: Config, root: Path) -> int:
    store = Store.open(cfg.state_dir / "state.db")
    live = {
        r["id"]
        for r in store.db.execute("select id, state from agent_runs")
        if State(r["state"]) not in TERMINAL
    }
    # plans, diffs and reports are the evidence commits link to: only logs and transcripts go (M3)
    evidence = {str(Path(r[0])) for r in store.db.execute("select path from artifacts")}
    old: list[tuple[Path, int]] = []
    for top, dirs, files in os.walk(root):  # never follows directory symlinks
        if Path(top) == root:
            dirs[:] = [d for d in dirs if d not in live]
        for name in files:
            p = Path(top) / name
            st = p.lstat()
            if (
                stat.S_ISREG(st.st_mode)  # symlinks are skipped
                and st.st_mtime < args.before
                and str(p) not in evidence
            ):
                old.append((p, st.st_size))
    size = sum(n for _, n in old)
    if args.apply:
        for p, _ in old:
            p.unlink()
        for top, _dirs, _files in os.walk(root, topdown=False):
            if Path(top) != root and not any(Path(top).iterdir()):
                Path(top).rmdir()
        store.audit(
            "operator",
            "prune",
            {
                "before": date.fromtimestamp(args.before).isoformat(),
                "files": len(old),
                "bytes": size,
                "runs": sorted({p.relative_to(root).parts[0] for p, _ in old}),
            },
        )
    verb = "removed" if args.apply else "would be removed (dry run; pass --apply)"
    print(f"prune: {len(old)} file(s), {size} bytes {verb}")
    return 0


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


def _discover(ws: Workspaces, ref: str) -> tuple[list[Candidate], list[Candidate]]:
    if ws.rev(ref) is None:  # else no document is read and "no work" looks like done (A1 #11)
        raise Refused(f"discovery_ref {ref!r} is not a commit in this repository")
    return discover(ws, ref)


def cmd_discover(args: argparse.Namespace) -> int:
    cfg, store, ws = _setup(args)
    found, excluded = _discover(ws, cfg.discovery_ref)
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


MAX_RUNS = 20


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
    lo = sub.add_parser("loop", help="bounded runs one after another, stopping at a boundary")
    lo.add_argument("--runtime", choices=["mock", "claude"], required=True)
    lo.add_argument("--script", help="mock runtime script (JSON)")
    lo.add_argument("--claude-bin", help="claude executable for the claude runtime")
    lo.add_argument("--max-runs", type=_max_runs, required=True, help=f"1..{MAX_RUNS}")
    lo.add_argument("--no-discover", action="store_true", help="only run already queued tasks")
    lo.set_defaults(func=cmd_loop)
    pr = sub.add_parser("prune", help="delete old artifact files (dry run unless --apply)")
    pr.add_argument("--before", type=_cutoff, required=True, help="YYYY-MM-DD, local midnight")
    pr.add_argument("--apply", action="store_true")
    pr.set_defaults(func=cmd_prune)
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
