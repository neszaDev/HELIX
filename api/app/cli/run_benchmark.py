"""Run retrieval dataset v2 and write evals/results/retrieval-v2-c<size>-o<overlap>.json.

uv run python -m app.cli.run_benchmark [--chunk-size 400] [--overlap 60] [--threshold 0.60]

No database, no network, no LLM: the local embedding model and the frozen corpus only.
"""

import argparse
import json

from app.core.config import get_settings
from app.modules.evaluations import benchmark
from app.modules.evaluations.runner import EVALS_DIR


def main(args: argparse.Namespace) -> int:
    s = get_settings()
    size = args.chunk_size or s.chunk_tokens
    overlap = s.chunk_overlap if args.overlap is None else args.overlap
    threshold = s.similarity_threshold if args.threshold is None else args.threshold
    report = benchmark.run(size, overlap, threshold)
    report["config"]["embedding_model"] = s.embedding_model
    out = EVALS_DIR / "results" / f"retrieval-v2-c{size}-o{overlap}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    pos, neg = report["summary"]["positives"], report["summary"]["no_answer"]
    print(f"{report['dataset']['name']} {report['dataset']['version']} c{size} o{overlap} -> {out}")
    print(
        f"doc_recall@1/5/10 {pos['doc_recall@1']}/{pos['doc_recall@5']}/{pos['doc_recall@10']}"
        f"  evidence_recall@5 {pos['evidence_recall@5']}  mrr@10 {pos['mrr@10']}"
        f"  ndcg@5 {pos['ndcg@5']}  no_answer_fpr {neg['false_positive_rate']}"
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int)
    parser.add_argument("--overlap", type=int)
    parser.add_argument("--threshold", type=float)
    raise SystemExit(main(parser.parse_args()))
