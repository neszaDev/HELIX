"""Run the retrieval eval for the demo org and write the result JSON to evals/results/.

uv run python -m app.cli.run_eval --chunk-size 700 --overlap 100 [--top-k 5] [--threshold 0.35]
"""

import argparse
import asyncio
import json
import sys

from app.cli.seed import seed_demo
from app.core.config import get_settings
from app.infrastructure.db import make_engine, make_sessionmaker
from app.modules.evaluations import service
from app.modules.evaluations.runner import EVALS_DIR
from app.modules.evaluations.schemas import EvalConfig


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
    async with make_sessionmaker(engine)() as db:
        demo = await seed_demo(db)
        run = await service.run_retrieval_eval(db, demo.org.id, None, "helix-core", config)
        if run.status == "COMPLETED" and args.baseline:
            await service.set_baseline(db, run)
        rows = await service.results(db, run.id)
    await engine.dispose()
    if run.status != "COMPLETED":
        print(f"evaluation {run.id} {run.status}", file=sys.stderr)
        return 1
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
                "results": [
                    {
                        "case_id": r.case_id,
                        "category": r.category,
                        "passed": r.passed,
                        "metrics": r.metrics,
                        "retrieved": r.details["retrieved"],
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
    sys.exit(asyncio.run(main(p.parse_args())))
