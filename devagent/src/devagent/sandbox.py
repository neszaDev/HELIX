"""Container isolation for agent-triggered execution (ARCHITECTURE §15).

Every gate that runs repository code runs here: the task worktree is the only host mount, there
is no network (or an internal one holding only a throwaway database), the user is not root, the
root filesystem is read-only, no capability is kept, and memory, CPUs, processes and time are
bounded. There is no host fallback: when isolation cannot be shown, the gate is UNVERIFIED.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

from devagent.config import Config, Sandbox
from devagent.policy import child_env, is_env_file
from devagent.workspace import WARN, git_metadata_in

__all__ = ["DockerSandbox", "build", "build_image", "env_file_in", "git_metadata_in"]

WORKDIR = "/work"
GATE_LABEL = "devagent.gate"
SANDBOX_LABEL = "devagent.sandbox"
PG_USER_ID = "999:999"  # the postgres user of the official image that pgvector builds on
PG_READY_S = 60
CTMP = "/tmp"  # noqa: S108 - the container's own tmpfs, never a host path
LAUNCH_FAILED = 125  # docker's own "could not run the container" code; run_gates: UNVERIFIED


class SandboxError(RuntimeError):
    pass


def _docker(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=child_env(),
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(["docker", *args], 1, "", str(e))


def image_tag(dockerfile: bytes, manifests: Sequence[tuple[str, bytes]]) -> str:
    """Content hash of the Dockerfile and the dependency manifests: the image's tag."""
    h = hashlib.sha256()
    for part in (dockerfile, *(x for path, data in manifests for x in (path.encode(), data))):
        h.update(len(part).to_bytes(8, "big") + part)
    return h.hexdigest()[:16]


def mount_refusal(worktree: Path, cfg: Config) -> str | None:
    """Why `worktree` must not be bind-mounted, or None. Only task worktrees qualify."""
    if worktree.is_symlink():
        return f"{worktree} is a symlink"
    wt, repo = worktree.resolve(), cfg.repo.resolve()
    home, root = Path.home().resolve(), cfg.worktree_root.resolve()
    if wt.is_relative_to(repo) or repo.is_relative_to(wt):
        return "refusing to mount the main checkout or a directory that holds it"
    if home.is_relative_to(wt):
        return "refusing to mount a home directory or a directory that holds one"
    if wt == root or not wt.is_relative_to(root):
        return f"{wt} is not a task worktree under the worktree root {root}"
    if "," in str(wt) or not wt.is_dir():
        return f"{wt} is not a plain directory"
    return None


def _env_name(rel: str) -> bool:
    name = PurePosixPath(rel).name.casefold()
    return is_env_file(rel) or name.endswith(".env") or name == ".envrc"


def env_file_in(worktree: Path) -> str | None:
    """The first env file (or directory) anywhere under `worktree`: `.env`, `.env.*` (not
    `.example`), `*.env` and `.envrc`, in any case, as a relative path."""
    for top, dirs, files in os.walk(worktree):
        dirs.sort()
        for name in sorted(dirs + files):
            rel = (Path(top) / name).relative_to(worktree).as_posix()
            if _env_name(rel):
                return rel
    return None


def _gitfile_aliases(worktree: Path) -> list[str]:
    """Other spellings of `.git` that reach the same file: a case-insensitive host disk would
    let `/work/.GIT` bypass the read-only mount of `/work/.git` (review R1)."""
    gitfile = worktree / ".git"
    out = []
    for letters in itertools.product("gG", "iI", "tT"):
        name = "." + "".join(letters)
        p = worktree / name
        if name != ".git" and p.exists() and os.path.samefile(p, gitfile):
            out.append(name)
    return out


def docker_run_argv(
    sb: Sandbox,
    *,
    name: str,
    image: str,
    worktree: Path,
    cwd_rel: str,
    argv: Sequence[str],
    network: str,
    extra_env: Mapping[str, str],
    user: str,
    nm_volume: str | None,
    labels: Sequence[str] = (),
) -> list[str]:
    rel = PurePosixPath(cwd_rel)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"gate directory {cwd_rel!r} must stay inside the worktree")
    workdir = WORKDIR if rel == PurePosixPath(".") else f"{WORKDIR}/{rel.as_posix()}"
    env = {"HOME": CTMP, "TMPDIR": CTMP, "CI": "1", **dict(sb.env), **extra_env}
    a = [
        "docker", "run", "--rm", "--init", "--pull", "never",
        "--name", name, "--label", f"{GATE_LABEL}=1",
        *(x for lb in labels for x in ("--label", lb)),
        "--network", network,
        "--read-only", "--tmpfs", f"{CTMP}:rw,nosuid,nodev,size={sb.tmpfs_mb}m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", user,
        "--memory", sb.memory, "--memory-swap", sb.memory,
        "--cpus", sb.cpus, "--pids-limit", str(sb.pids),
        "--mount", f"type=bind,src={worktree},dst={WORKDIR}",
    ]  # fmt: skip
    if (worktree / ".git").is_file():  # read-only over itself: a gate cannot repoint it (S1)
        for name in (".git", *_gitfile_aliases(worktree)):
            a += ["--mount", f"type=bind,src={worktree / '.git'},dst={WORKDIR}/{name},readonly"]
    if nm_volume:
        a += ["--mount", f"type=volume,src={nm_volume},dst={WORKDIR}/node_modules,readonly"]
    for c in sb.cache_dirs:
        a += ["--mount", f"type=tmpfs,dst={WORKDIR}/{c},tmpfs-mode=1777"]
    a += ["--workdir", workdir]
    for k, v in sorted(env.items()):
        a += ["--env", f"{k}={v}"]  # always NAME=value: a bare NAME copies the host's value
    return [*a, image, *argv]


def _git_show(repo: Path, ref: str, path: str) -> bytes:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=repo,
        capture_output=True,
        env=child_env(),
        check=False,
    )
    if proc.returncode != 0:
        raise SandboxError(f"{path} is not in {ref}")
    return proc.stdout


class DockerSandbox:
    """The production executor for every gate that is neither `host` nor `unsupported`."""

    def __init__(self, config: Config) -> None:
        if config.sandbox is None:
            raise SandboxError("no [sandbox] section in the config")
        self.cfg, self.sb = config, config.sandbox
        repo_id = hashlib.sha256(str(config.repo.resolve()).encode()).hexdigest()[:16]
        self.repo_label = f"devagent.repo={repo_id}"  # reap() touches only this repo's leftovers

    def reap(self) -> list[str]:
        """Remove this repo's gate and postgres containers and networks left by a crash.

        Safe because the run lock allows one orchestrator per repo (S3)."""
        removed: list[str] = []
        for kind in ("ps", "network"):
            ls = ("ps", "-aq") if kind == "ps" else ("network", "ls", "-q")
            ids = _docker(*ls, "--filter", f"label={self.repo_label}").stdout.split()
            if not ids:
                continue
            fmt = "{{.Name}}"
            names = _docker("inspect", "--format", fmt, *ids).stdout.split()
            rm = ("rm", "-fv") if kind == "ps" else ("network", "rm")
            if _docker(*rm, *ids).returncode == 0:
                removed += [n.lstrip("/") for n in names]
        return removed

    def workdir(self, worktree: Path) -> str:
        return WORKDIR

    def _tag(self, worktree: Path) -> str:
        files = []
        for m in self.sb.manifests:
            p = worktree / m
            if p.is_symlink() or not p.is_file():
                raise SandboxError(
                    f"manifest {m} is missing or a symlink: rebuild the sandbox image"
                )
            files.append((m, p.read_bytes()))
        return image_tag((self.cfg.repo / self.sb.dockerfile).read_bytes(), files)

    def preflight(self, worktree: Path) -> str | None:
        """Why isolation cannot be shown for `worktree`, or None when every check holds."""
        why = mount_refusal(worktree, self.cfg)
        if why:
            return why
        env = env_file_in(worktree)
        if env:
            return f"env file {env} in the worktree: refusing to mount it"
        planted = git_metadata_in(worktree)
        if planted:
            return f"git metadata at {planted} in the worktree: refusing to mount it; {WARN}"
        try:
            tag = self._tag(worktree)
        except (OSError, SandboxError) as e:
            return str(e)
        if _docker("version", "--format", "{{.Server.Version}}", timeout=20).returncode != 0:
            return "docker is not reachable"
        if _docker("image", "inspect", f"{self.sb.image}:{tag}").returncode != 0:
            return f"no sandbox image {self.sb.image}:{tag}: rebuild the sandbox image"
        if self.sb.node_modules and _docker("volume", "inspect", f"devagent-nm-{tag}").returncode:
            return f"no node_modules volume devagent-nm-{tag}: rebuild the sandbox image"
        return None

    def run(
        self,
        argv: Sequence[str],
        worktree: Path,
        cwd_rel: str,
        timeout_s: int,
        log: Path,
        services: Sequence[str] = (),
    ) -> tuple[int | None, str]:
        why = self.preflight(worktree)  # again: the worktree may have changed since
        if why:
            return LAUNCH_FAILED, why
        tag = self._tag(worktree)
        gitfile = worktree / ".git"
        snapshot = gitfile.read_bytes() if gitfile.is_file() else None
        suffix = uuid.uuid4().hex[:12]
        teardown: list[tuple[str, ...]] = []
        tmp: str | None = None
        try:
            network, extra = "none", dict[str, str]()
            if "postgres" in services:
                tmp = tempfile.mkdtemp(prefix="devagent-pg-")
                network, extra = self._postgres(suffix, Path(tmp), teardown)
            cmd = docker_run_argv(
                self.sb,
                name=f"devagent-gate-{suffix}",
                image=f"{self.sb.image}:{tag}",
                worktree=worktree.resolve(),
                cwd_rel=cwd_rel,
                argv=argv,
                network=network,
                extra_env=extra,
                user=f"{os.getuid()}:{os.getgid()}",
                nm_volume=f"devagent-nm-{tag}" if self.sb.node_modules else None,
                labels=(self.repo_label,),
            )
            code, why = _wait(cmd, f"devagent-gate-{suffix}", timeout_s, log)
            if snapshot is not None and _restore_gitfile(gitfile, snapshot):
                return LAUNCH_FAILED, "the gate changed the worktree gitfile; it was restored"
            planted = git_metadata_in(worktree)
            if planted:  # host git must never run there now; the guard refuses it too
                return LAUNCH_FAILED, f"the gate left git metadata at {planted}: {WARN}"
            return code, why
        except SandboxError as e:
            return LAUNCH_FAILED, str(e)
        finally:
            for args in reversed(teardown):
                _docker(*args)
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)

    def _postgres(
        self, suffix: str, tmp: Path, teardown: list[tuple[str, ...]]
    ) -> tuple[str, dict[str, str]]:
        pg = self.sb.postgres
        if pg is None:
            raise SandboxError("the postgres service is not configured")
        net, host = f"devagent-net-{suffix}", f"devagent-pg-{suffix}"
        if _docker(
            "network", "create", "--internal", "--label", f"{GATE_LABEL}=1",
            "--label", self.repo_label, net,
        ).returncode:  # fmt: skip
            raise SandboxError("cannot create the internal network")
        teardown.append(("network", "rm", net))
        init: list[str] = []
        if pg.init:
            (tmp / "init.sql").write_bytes(_git_show(self.cfg.repo, self.cfg.base_branch, pg.init))
            tmp.chmod(0o755)
            (tmp / "init.sql").chmod(0o644)
            init = ["--mount", f"type=bind,src={tmp},dst=/docker-entrypoint-initdb.d,readonly"]
        owner = "uid=999,gid=999"
        started = _docker(
            "run", "-d", "--pull", "never", "--name", host, "--label", f"{GATE_LABEL}=1",
            "--label", self.repo_label,
            "--network", net, "--read-only", "--user", PG_USER_ID,
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", "1g", "--memory-swap", "1g", "--pids-limit", "256",
            # the exact VOLUME path of the image, or Docker adds an on-disk anonymous volume (S2)
            "--tmpfs", f"/var/lib/postgresql/data:rw,size=1024m,{owner}",
            "--tmpfs", f"/var/run/postgresql:rw,{owner}", "--tmpfs", f"{CTMP}:rw,{owner}",
            "--env", f"POSTGRES_USER={pg.user}", "--env", f"POSTGRES_PASSWORD={pg.user}",
            "--env", f"POSTGRES_DB={pg.database}", *init, pg.image,
        )  # fmt: skip
        teardown.append(("rm", "-fv", host))
        if started.returncode:
            raise SandboxError(f"postgres did not start: {started.stderr.strip()[:300]}")
        deadline = time.monotonic() + PG_READY_S
        # TCP on 127.0.0.1: the entrypoint's init-time server listens on the socket only
        while _docker(
            "exec", host, "pg_isready", "-q", "-h", "127.0.0.1", "-U", pg.user, "-d", pg.database
        ).returncode:
            if time.monotonic() > deadline:
                raise SandboxError(f"postgres not ready after {PG_READY_S}s")
            time.sleep(0.5)
        return net, {k: v.replace("{host}", host) for k, v in pg.env}


def _restore_gitfile(gitfile: Path, snapshot: bytes) -> bool:
    """True when the gate changed the gitfile; it is then put back as it was (review R1)."""
    if not gitfile.is_symlink() and gitfile.is_file() and gitfile.read_bytes() == snapshot:
        return False
    if gitfile.is_symlink() or gitfile.is_file():
        gitfile.unlink()
    if not gitfile.exists():  # a directory stays, and git_metadata_in refuses it
        gitfile.write_bytes(snapshot)
    return True


def _wait(cmd: list[str], name: str, timeout_s: int, log: Path) -> tuple[int | None, str]:
    with log.open("wb") as out:
        proc = subprocess.Popen(
            cmd,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=child_env(),
            start_new_session=True,
        )
        try:
            return proc.wait(timeout=timeout_s), ""
        except subprocess.TimeoutExpired:
            removed = _docker("rm", "-fv", name)  # the container, not only the client
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):  # macOS: EPERM once the leader exited
                proc.kill()
            proc.wait()
            gone = _docker("inspect", name)
            if "no such" not in gone.stderr.lower():  # still there, or unknown (R4, V2)
                err = (removed.stderr or gone.stderr).strip()[:200]
                return LAUNCH_FAILED, f"timeout; container {name} could not be removed: {err}"
            return None, f"timeout after {timeout_s}s"


def build_image(
    dockerfile: bytes,
    files: Sequence[tuple[str, bytes]],
    image: str,
    log: Path,
    build_files: Sequence[tuple[str, bytes]] = (),
) -> str:
    """Build `image:<content tag>` from a Dockerfile and manifest files. Manifests can run code
    at build time (lifecycle scripts, build backends), so callers pass the base branch's only.
    `build_files` join the context but not the tag: a task may edit them (review R-M4)."""
    ref = f"{image}:{image_tag(dockerfile, files)}"
    with tempfile.TemporaryDirectory(prefix="devagent-build-") as ctx:
        (Path(ctx) / "Dockerfile").write_bytes(dockerfile)
        for path, data in (*files, *build_files):
            (Path(ctx) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(ctx) / path).write_bytes(data)
        with log.open("wb") as out:
            code = subprocess.run(
                ["docker", "build", "--label", f"{SANDBOX_LABEL}=1", "-t", ref, ctx],
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=child_env(),
                timeout=3600,
                check=False,
            ).returncode
    if code != 0:
        raise SandboxError(f"docker build failed with exit {code}; see {log}")
    return ref


def build(cfg: Config, log: Path) -> str:
    """`devagent sandbox build`: the image from the base branch's manifests (never an agent
    branch's, review S4), and its node_modules volume."""
    ref = cfg.base_branch
    if cfg.sandbox is None:
        raise SandboxError("no [sandbox] section in the config")
    sb = cfg.sandbox
    files = [(m, _git_show(cfg.repo, ref, m)) for m in sb.manifests]
    extra = [(f, _git_show(cfg.repo, ref, f)) for f in sb.build_files]
    image = build_image((cfg.repo / sb.dockerfile).read_bytes(), files, sb.image, log, extra)
    if sb.node_modules:
        vol = f"devagent-nm-{image.rsplit(':', 1)[1]}"
        _docker("volume", "rm", "-f", vol)
        steps = (
            ("volume", "create", "--label", f"{SANDBOX_LABEL}=1", vol),
            # an empty named volume is seeded from the image's content at the mount point
            ("run", "--rm", "--pull", "never", "--network", "none",
             "--mount", f"type=volume,src={vol},dst={WORKDIR}/node_modules", image, "true"),
        )  # fmt: skip
        for args in steps:
            proc = _docker(*args, timeout=900)
            if proc.returncode:
                raise SandboxError(f"docker {args[0]} failed: {proc.stderr.strip()[:300]}")
    return image
