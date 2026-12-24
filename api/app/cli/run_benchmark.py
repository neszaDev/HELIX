"""Run retrieval dataset v2 and write evals/results/retrieval-v2-c<size>-o<overlap>.json.

uv run python -m app.cli.run_benchmark [--chunk-size 400] [--overlap 60] [--threshold 0.60]

No database, no network, no LLM: the local embedding model and the frozen corpus only.
"""

import argparse

from app.core.config import get_settings
from app.modules.evaluations import benchmark


def main(args: argparse.Namespace) -> int:
    s = get_settings()
    size = args.chunk_size or s.chunk_tokens
    overlap = s.chunk_overlap if args.overlap is None else args.overlap
    threshold = s.similarity_threshold if args.threshold is None else args.threshold
    report = benchmark.run(size, overlap, threshold)
    out = benchmark.result_path(size, overlap)
    out.write_text(benchmark.result_text(report))
    summary = report["summary"]
    print(f"{report['dataset']['name']} {report['dataset']['version']} c{size} o{overlap} -> {out}")
    for label, family in (("readable", summary), ("all cases", summary["all_cases"])):
        pos, neg = family["positives"], family["no_answer"]
        print(
            f"{label} ({pos['cases']} answerable): doc_recall@1/5/10 {pos['doc_recall@1']}/"
            f"{pos['doc_recall@5']}/{pos['doc_recall@10']}  mrr@10 {pos['mrr@10']}"
            f"  no_answer_fpr {neg['false_positive_rate']}"
            f" ({neg['false_positives']}/{neg['cases']})"
        )
    print(f"unreadable queries (left out of 'readable'): {summary['unreadable_queries']['cases']}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int)
    parser.add_argument("--overlap", type=int)
    parser.add_argument("--threshold", type=float)
    raise SystemExit(main(parser.parse_args()))
