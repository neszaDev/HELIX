"""Isolation boundaries proven from inside a real container (ARCHITECTURE §15).

Each test runs a probe through DockerSandbox and asserts on what the probe saw. These tests need
Docker; without it they fail. They are never skipped, because a skipped boundary test proves
nothing.
"""

import os
import subprocess
from pathlib import Path

import pytest

from devagent.config import Config, load_config
from devagent.sandbox import GATE_LABEL, DockerSandbox
from devagent.verify import run_gates
from tests.conftest import SANDBOX_TOML


@pytest.fixture
def box(tmp_path: Path, repo: Path, sandbox_image: str) -> tuple[DockerSandbox, Path, Config]:
    (tmp_path / "c.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
    )
    cfg = load_config(tmp_path / "c.toml", repo=repo)
    wt = tmp_path / "wt" / "task-1"
    wt.mkdir(parents=True)
    (wt / "hello.txt").write_text("hi\n")
    return DockerSandbox(cfg), wt, cfg


def probe(
    box: tuple[DockerSandbox, Path, Config], script: str, timeout: int = 60
) -> tuple[int | None, str]:
    sb, wt, _ = box
    log = wt.parent.parent / f"probe-{len(list(wt.parent.parent.glob('probe-*')))}.log"
    assert sb.preflight(wt) is None
    code, why = sb.run(["sh", "-c", script], wt, ".", timeout, log)
    return code, log.read_text() + why


def _ours() -> list[str]:
    out = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label={GATE_LABEL}=1"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return out.split()


def test_no_network_route_and_no_egress(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(box, "cat /proc/net/route")
    assert code == 0 and len(out.strip().splitlines()) == 1  # header only: no route at all
    code, out = probe(
        box, "ls /sys/class/net; wget -T 3 -q -O- http://1.1.1.1/ && echo EGRESS; echo end"
    )
    assert "end" in out and "EGRESS" not in out and "eth0" not in out


def test_runs_as_the_host_user_not_root(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(box, "id -u; id -g")
    assert code == 0
    assert out.split()[:2] == [str(os.getuid()), str(os.getgid())]
    assert out.split()[0] != "0"


def test_host_environment_and_credentials_do_not_reach_the_container(box, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-canary-123")
    monkeypatch.setenv("DEVAGENT_CANARY", "leak-canary-456")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/ssh-canary.sock")
    code, out = probe(box, "env")
    assert code == 0
    assert "canary" not in out
    names = {ln.split("=", 1)[0] for ln in out.splitlines() if "=" in ln}
    assert names <= {
        "PATH",
        "HOSTNAME",
        "HOME",
        "CI",
        "TMPDIR",
        "PWD",
        "SHLVL",
        "TERM",
        "container",
    }


def test_only_the_worktree_is_mounted_from_the_host(box) -> None:  # type: ignore[no-untyped-def]
    _, wt, cfg = box
    code, out = probe(box, "cat /proc/self/mountinfo")
    assert code == 0
    host_mounts = []
    for line in out.splitlines():
        if " - " not in line:
            continue
        left, right = line.split(" - ", 1)
        fstype = right.split()[0]
        if fstype in ("fakeowner", "virtiofs", "grpcfuse") or fstype.startswith("fuse"):
            host_mounts.append((left.split()[3], left.split()[4]))  # (host root, mount point)
    assert [m for _, m in host_mounts] == ["/work"]
    assert host_mounts[0][0].endswith(str(wt).removeprefix("/private"))
    assert str(cfg.repo) not in out


def test_no_docker_socket_ssh_agent_home_or_main_checkout(box) -> None:  # type: ignore[no-untyped-def]
    _, _, cfg = box
    home = str(Path.home())
    script = (
        "for p in /var/run/docker.sock /run/docker.sock /run/host-services/ssh-auth.sock "
        f"/run/host-services/docker.proxy.sock {home} {cfg.repo} /Users /root/.ssh; do "
        '[ -e "$p" ] && echo "PRESENT $p"; done; echo done'
    )
    code, out = probe(box, script)
    assert code == 0 and "done" in out
    assert "PRESENT" not in out


def test_root_filesystem_is_read_only_but_worktree_and_tmp_are_writable(box) -> None:  # type: ignore[no-untyped-def]
    _, wt, _ = box
    _, out = probe(
        box,
        "touch /etc/x 2>&1 && echo ROOTW; touch /usr/bin/x 2>&1 && echo USRW; "
        "touch /tmp/ok /work/ok && echo OK",
    )
    assert "ROOTW" not in out and "USRW" not in out and "OK" in out
    assert (wt / "ok").exists()
    # a non-root user cannot write /etc anyway, so check the mount flag itself
    _, out = probe(box, "cat /proc/self/mountinfo")
    [root] = [ln.split() for ln in out.splitlines() if ln.split()[4:5] == ["/"]]
    assert root[5].split(",")[0] == "ro"


def test_no_capabilities_and_no_new_privileges(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(box, "grep -E '^(CapEff|CapPrm|CapBnd|NoNewPrivs)' /proc/self/status")
    assert code == 0
    fields = dict(ln.split(":\t") for ln in out.splitlines() if ":\t" in ln)
    assert int(fields["CapEff"], 16) == 0 and int(fields["CapPrm"], 16) == 0
    assert int(fields["CapBnd"], 16) == 0
    assert fields["NoNewPrivs"].strip() == "1"


def test_memory_pids_and_cpu_limits_are_applied(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(
        box,
        "cd /sys/fs/cgroup && cat memory.max memory.swap.max pids.max cpu.max",
    )
    assert code == 0
    mem, swap, pids, cpu = out.split("\n")[:4]
    assert int(mem) == 256 * 1024 * 1024
    assert swap.strip() == "0"  # --memory-swap equal to --memory: no swap
    assert int(pids) == 128
    assert cpu.split()[0] == "100000"  # 1 CPU at the default 100000us period


def test_tmp_is_a_small_tmpfs(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(box, "grep ' /tmp ' /proc/self/mountinfo")
    assert code == 0 and "tmpfs" in out and "size=16384k" in out and "nosuid" in out


def test_timeout_kills_and_removes_the_container(box) -> None:  # type: ignore[no-untyped-def]
    sb, wt, _ = box
    log = wt.parent.parent / "timeout.log"
    code, why = sb.run(["sleep", "60"], wt, ".", 2, log)
    assert code is None and "timeout" in why
    assert _ours() == []


def test_exit_code_and_output_come_back(box) -> None:  # type: ignore[no-untyped-def]
    code, out = probe(box, "cat hello.txt; exit 3")
    assert code == 3 and "hi" in out


def test_missing_command_is_unverified_through_run_gates(box) -> None:  # type: ignore[no-untyped-def]
    from devagent.config import Gate

    sb, wt, _ = box
    [r] = run_gates(
        wt, [Gate("g", ("no-such-binary",))], "any", "FAIL", wt.parent.parent / "l", executor=sb
    )
    assert r.result == "UNVERIFIED"


def test_env_file_in_the_worktree_refuses_and_starts_nothing(box) -> None:  # type: ignore[no-untyped-def]
    sb, wt, _ = box
    (wt / "api").mkdir()
    (wt / "api" / ".env.local").write_text("GROQ_API_KEY=x\n")
    assert "env" in (sb.preflight(wt) or "")
    from devagent.config import Gate

    marker = wt / "marker"
    [r] = run_gates(
        wt, [Gate("g", ("touch", "marker"))], "any", "PASS", wt.parent.parent / "l", executor=sb
    )
    assert r.result == "UNVERIFIED" and not marker.exists() and _ours() == []


def test_main_checkout_is_refused(box) -> None:  # type: ignore[no-untyped-def]
    sb, _, cfg = box
    assert sb.preflight(cfg.repo)  # the reason text is pinned in test_sandbox.py


def test_changed_manifest_means_rebuild_not_a_stale_image(box, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _, wt, cfg = box
    (tmp_path / "c2.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
        'manifests = ["package.json"]\n'
    )
    sb = DockerSandbox(load_config(tmp_path / "c2.toml", repo=cfg.repo))
    (wt / "package.json").write_text('{"name": "changed"}\n')
    assert "rebuild" in (sb.preflight(wt) or "")


def test_postgres_service_is_reachable_on_an_internal_network_only(box, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _, wt, cfg = box
    (tmp_path / "c3.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
        '[sandbox.postgres]\nimage = "pgvector/pgvector:pg17"\ndatabase = "helix"\nuser = "helix"\n'
        'env = { PG_URL = "postgresql://helix:helix@{host}:5432" }\n'
    )
    sb = DockerSandbox(load_config(tmp_path / "c3.toml", repo=cfg.repo))
    log = tmp_path / "pg.log"
    script = (
        'h=${PG_URL#*@}; h=${h%%:*}; nc -z -w 5 "$h" 5432 && echo PG_OK; '
        "wget -T 3 -q -O- http://1.1.1.1/ && echo EGRESS; echo end"
    )
    code, why = sb.run(["sh", "-c", script], wt, ".", 120, log, services=("postgres",))
    out = log.read_text()
    assert code == 0, out + why
    assert "PG_OK" in out and "EGRESS" not in out
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label={GATE_LABEL}=1"], capture_output=True, text=True
    ).stdout.split()
    nets = subprocess.run(
        ["docker", "network", "ls", "-q", "--filter", f"label={GATE_LABEL}=1"],
        capture_output=True,
        text=True,
    ).stdout.split()
    assert left == [] and nets == []


def test_a_gate_beside_postgres_cannot_reach_the_developer_stack(box, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    # N8a: the e2e gate runs API, web and browser on this network. The author's own stack
    # publishes db, api and web on the host (5432, 8000, 3000), reachable only through a route out.
    _, wt, cfg = box
    (tmp_path / "c4.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
        '[sandbox.postgres]\nimage = "pgvector/pgvector:pg17"\ndatabase = "helix"\nuser = "helix"\n'
    )
    sb = DockerSandbox(load_config(tmp_path / "c4.toml", repo=cfg.repo))
    log = tmp_path / "dev.log"
    script = (
        "awk 'NR > 1 && $2 == \"00000000\"' /proc/net/route | grep -q . && echo DEFAULT_ROUTE; "
        "for h in host.docker.internal gateway.docker.internal 172.17.0.1 192.168.65.254; do "
        "for p in 5432 8000 3000; do nc -z -w 3 $h $p && echo REACHED $h:$p; done; done; echo end"
    )
    code, why = sb.run(["sh", "-c", script], wt, ".", 180, log, services=("postgres",))
    out = log.read_text()
    assert code == 0, out + why
    assert "end" in out and "REACHED" not in out and "DEFAULT_ROUTE" not in out, out


def test_cli_sandbox_build_builds_from_the_base_branch_and_audits(cli) -> None:  # type: ignore[no-untyped-def]
    from devagent.sandbox import image_tag
    from devagent.store import Store
    from tests.conftest import TEST_DOCKERFILE, TEST_IMAGE

    c = cli()
    proc = c("sandbox", "build")
    assert proc.returncode == 0, proc.stderr
    ref = f"{TEST_IMAGE}:{image_tag(TEST_DOCKERFILE.read_bytes(), [])}"
    assert proc.stdout.strip() == ref
    events = [
        r["detail_json"]
        for r in Store.open(c.db_path).db.execute(
            "select detail_json from audit_events where kind = ?", ("sandbox_build",)
        )
    ]
    assert len(events) == 1 and ref in events[0] and '"ref": "main"' in events[0]
