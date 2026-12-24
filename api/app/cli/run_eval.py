"""Run an eval for the demo org and write the result JSON to evals/results/.

uv run python -m app.cli.run_eval --chunk-size 700 --overlap 100 [--top-k 5] [--threshold 0.35]
uv run python -m app.cli.run_eval --suite full --pace-s 20 [--baseline]
uv run python -m app.cli.run_eval --suite agent --pace-s 20

`--suite full` adds the answer and agent suites: real agent runs through the configured free
model (LLM_PROVIDER), plus the faithfulness judge. It stops cleanly when the quota runs out.
`--suite agent` runs only the 22 agent cases (no retrieval, no judge), to fit one day's quota.
"""

import argparse
import asyncio
import json
import sys
from datetime import date
from typing import Any

from app.cli.business_data import seed_business_data
from app.cli.seed import seed_demo, seed_demo_documents
from app.core.config import get_settings
from app.infrastructure.db import make_engine, make_sessionmaker
from app.infrastructure.llm.factory import build_slots
from app.modules.evaluations import service
from app.modules.evaluations.runner import EVALS_DIR
from app.modules.evaluations.schemas import EvalConfig


def failed(run: Any) -> bool:
    """Only a quota stop is a clean partial run; a crashed case (internal_error) fails CI."""
    stopped = run.summary.get("stopped") if run.summary else None
    return run.status != "COMPLETED" and stopped != "quota_exceeded"


async def main(args: argparse.Namespace) -> int:
    s = get_settings()
    config = EvalConfig(
        chunk_size=args.chunk_size or s.chunk_tokens,
        overlap=s.chunk_overlap if args.overlap is None else args.overlap,
        top_k=args.top_k or s.top_k,
        threshold=s.similarity_threshold if args.threshold is None else args.threshold,
        embedding_model=s.embedding_model,
    )
    engine = make_engine(s)
    maker = make_sessionmaker(engine)
    async with maker() as db:
        demo = await seed_demo(db)
        if args.suite in ("full", "agent"):
            await seed_business_data(db, demo.org.id)
            await seed_demo_documents(db, demo)
            run = await service.run_full_eval(
                db,
                maker,
                s,
                build_slots(s),
                demo.org.id,
                demo.admin.id,
                args.pace_s,
                agent_only=args.suite == "agent",
            )
        else:
            run = await service.run_retrieval_eval(db, demo.org.id, None, "helix-core", config)
        if run.status == "COMPLETED" and args.baseline:
            await service.set_baseline(db, run)
        rows = await service.results(db, run.id)
    await engine.dispose()
    if failed(run):
        print(f"evaluation {run.id} {run.status}", file=sys.stderr)
        return 1
    if args.suite in ("full", "agent"):
        model = s.llm_model.replace("/", "_") or s.llm_provider
        out = EVALS_DIR / "results" / f"{args.suite}-v1-{model}-{date.today().isoformat()}.json"
    else:
        out = EVALS_DIR / "results" / f"retrieval-v1-c{config.chunk_size}-o{config.overlap}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "run_id": str(run.id),
                "dataset": run.dataset_name,
                "dataset_version": run.dataset_version,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
                "config": run.config,
                "summary": run.summary,
                "status": run.status,
                "results": [
                    {
                        "case_id": r.case_id,
                        "category": r.category,
                        "passed": r.passed,
                        "metrics": r.metrics,
                        **(
                            {"retrieved": r.details["retrieved"]}
                            if "retrieved" in r.details
                            else {"details": r.details}
                        ),
                    }
                    for r in rows
                ],
            },
            indent=2,
        )
        + "\n"
    )
    summary = {k: v for k, v in run.summary.items() if k != "threshold_sweep"}
    print(json.dumps(summary, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--chunk-size", type=int)
    p.add_argument("--overlap", type=int)
    p.add_argument("--top-k", type=int)
    p.add_argument("--threshold", type=float)
    p.add_argument("--baseline", action="store_true", help="mark this run as the baseline")
    p.add_argument("--suite", choices=["retrieval", "full", "agent"], default="retrieval")
    p.add_argument("--pace-s", type=float, default=0, help="pause between agent cases (TPM)")
    sys.exit(asyncio.run(main(p.parse_args())))
