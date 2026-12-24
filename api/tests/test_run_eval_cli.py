from types import SimpleNamespace

from app.cli.run_eval import failed


def test_only_a_quota_stop_counts_as_a_clean_partial_run() -> None:
    # review of brief §9 M8: a suite that crashed (internal_error) must fail CI, not exit 0
    def run(status: str, stopped: str | None) -> SimpleNamespace:
        return SimpleNamespace(status=status, summary={"stopped": stopped})

    assert not failed(run("COMPLETED", None))
    assert not failed(run("FAILED", "quota_exceeded"))
    assert failed(run("FAILED", "internal_error"))
    assert failed(SimpleNamespace(status="FAILED", summary=None))
