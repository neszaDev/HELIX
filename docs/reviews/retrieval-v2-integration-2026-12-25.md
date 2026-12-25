# Retrieval dataset v2 and mutation harness: integration review (2026-12-25)

Scope: branch `product-retrieval-dataset-v2` against `m9-deploy-readiness`. Every number below comes from a command run during this review; the raw logs stayed local and are not committed. Statuses: PASS, FAIL, SKIPPED, BLOCKED, UNVERIFIED.

**Decision: `READY_WITH_DOCUMENTED_LIMITATIONS`.** Every gate passed on both platforms on the final code commit `3cb28e9`. No CRITICAL or HIGH findings. The MEDIUM findings were fixed or resolved with new evidence. The accepted LOW items and the risks below stay open. Nothing was merged, pushed or deployed.

## 1. Git state

| Item | Value |
|---|---|
| Feature branch | `product-retrieval-dataset-v2` |
| Final code commit | `3cb28e9`; the evidence commit that adds this report sits on top of it |
| Target branch | `m9-deploy-readiness` at `71436b1` (unchanged since the branch started) |
| Merge base | `71436b1`, the target HEAD, so a merge is a fast-forward |
| Working tree before each final run | clean (`git status --porcelain` empty) |
| Backups | tags `backup/pre-m19-m29-merge-20261224-213927` and `backup/pre-product-merge-20261224-180507`; not touched |

Commits `71436b1..3cb28e9`:

| Commit | Subject |
|---|---|
| `aa1ba43` | feat(evals): retrieval dataset v2, a harder deterministic benchmark |
| `9000ea5` | fix(evals): v2 results are platform-specific; fingerprint model files only |
| `9b5fc06` | docs(progress): record retrieval dataset v2 sandbox evidence |
| `14dd7fd` | fix(evals): visible strict score check; protect every v2 result file |
| `8904f2f` | test(evals): add reproducible retrieval mutation harness |
| `c69cf1e` | fix(evals): score-drift probes a Linux-only score; harness survives collect timeouts (this review) |
| `3cb28e9` | test(evals): pin the score-drift readers; correct catalog and Thai notes (this review) |

Merge simulation:
- How: a throwaway detached worktree at `m9-deploy-readiness`, then `git merge --no-ff --no-commit product-retrieval-dataset-v2`.
- Result: "Automatic merge went well", 0 conflicts, 63 files staged, and the merged tree was identical to the feature tree.
- None of these files changed: lockfiles, `pyproject.toml`, CI, docker or `env/`.
- The simulation was aborted and the worktree removed. The target branch was not modified. The target has not moved since, so the result still holds for `3cb28e9`.

## 2. Change inventory

The diff from `71436b1` covers 63 files.

| Area | Files | Runtime impact | Tests |
|---|---|---|---|
| Benchmark (new, CLI only) | `api/app/modules/evaluations/benchmark.py`, `api/app/cli/run_benchmark.py` | None on the product. These modules are not imported by the API, `rag.retrieve` or ingestion. | `api/tests/test_retrieval_benchmark.py` (47 tests) |
| Shared helpers (additive) | `api/app/infrastructure/embeddings.py`: `query_tokens()` and `model_dir()`, both used by the benchmark only | None. Existing functions are unchanged. | benchmark tests |
| | `api/app/modules/evaluations/corpus.py`: `CorpusIndex(documents=None)` | None. The default path is unchanged, and the v1 eval still calls `CorpusIndex(size, overlap)`. | existing eval tests |
| | `api/app/modules/evaluations/metrics.py`: wider type hints, plus new `ndcg_at_k` and `chance_recall_at_k` | None. The bodies of `recall_at_k`, `precision_at_k` and `mrr` are unchanged, and the v1 runner calls them the same way. | benchmark tests, existing eval tests |
| Dataset (new) | `api/evals/datasets/retrieval-v2.jsonl` (178 cases), `api/evals/corpus/v2/**` (35 documents plus manifest) | None | 16 label and dataset checks |
| Committed results (new) | `api/evals/results/retrieval-v2-c{200-o30,400-o60,700-o100}.json`, `retrieval-v2-mutation-check.txt` (the historical record) | None | committed-result tests |
| Mutation harness (new) | `api/evals/mutation/{harness.py,mutations.py,README.md}`, `api/tests/test_mutation_harness.py` (35 tests) | None. It is a local developer tool and is not in CI. | its own self-tests |
| Evidence | `api/evals/results/mutation-runs/*` | None | — |
| Docs | `api/evals/README.md`, `docs/EVAL_REPORT.md`, `docs/PRODUCT_ROADMAP.md`, `docs/PROGRESS.md`, `wiki/evaluations.md`, `wiki/log.md`, this report | None | — |
| Config | `.gitignore`: one line, `api/evals/mutation/reports/` | None | — |

Impact summary:
- API: none. Schema and migrations: none.
- Dependencies: none. `pyproject.toml` and `uv.lock` are unchanged.
- Dataset: new files only. Labels and corpus are unchanged since `aa1ba43` (`git diff --stat aa1ba43 HEAD -- api/evals/datasets api/evals/corpus` is empty).
- Every addition is needed by the benchmark, the harness or their evidence.

## 3. Benchmark integrity

**Fingerprints.**

| Item | Value |
|---|---|
| Dataset | `helix-retrieval-v2`, version `2-edf9fe9c`, sha256 `edf9fe9c2272c45f075ad8be113c1d494ee563c437a58557fcc75fdf3f2153fb`; 178 cases, 35 documents |
| Code fingerprint | `a30d328c513179d5e8573b5d3f01f2290a46290e8add1c70283373cd5155bd62` |
| Model fingerprint | `dcc52dedc73755de62156d8cce48d99856550891584e3a4a35d23f6f178fa9a8` (`BAAI/bge-small-en-v1.5`) |
| Runtime | Python 3.12.16, fastembed 0.10.0, numpy 2.5.5, onnxruntime 1.32.0, pypdf 7.4.2, tokenizers 0.23.3 |

- **Dataset checksum:** identical in all three result files.
- **Code fingerprint:** the 11 hashed files in `CODE_FILES` equal the AST import closure of `benchmark.py` (`test_code_fingerprint_covers_every_app_module_the_benchmark_imports`). All `app` package `__init__.py` files are empty. Missing files raise. The hash order is the sorted list.
- **Model fingerprint:**
  - It hashes the snapshot fastembed actually loaded, recursively, keyed by relative path.
  - It refuses linked directories, dangling links and links that leave the model cache.
  - The host value equals the Linux value: `test_committed_result_matches_this_benchmark` compares it on every platform and passed on the host.
- **Runtime versions:** the library versions equal `api/uv.lock`. `.python-version` pins `3.12`; the host runs 3.12.14 and the image 3.12.16.

**Platform checks:**
- Linux aarch64 compares all three files byte for byte (`test_committed_scores_reproduce_exactly`): PASS in the sandbox. On the host it is SKIPPED, visibly, 3 times.
- Dataset, settings, code, model, library versions and summary-to-case reconciliation for all three configs are checked on every platform: PASS on both.

**Independent recomputation.**
- What: a standalone script with no app imports re-derived these from each committed case row:
  - recall@k, MRR@10 and graded nDCG@5/10;
  - chunk and document precision@5, and kept recall@5;
  - best and relevant-best scores, grounded and hard-negative flags;
  - false positives and lures.
- Then it rebuilt the readable, unreadable, all-case and 15 group summaries.
- Result: 0 mismatches in each of the three configs, covering 2239 case values per config plus every summary family.
- Separately, 168 numbers in `docs/EVAL_REPORT.md` §4.3 were checked against the JSON: 0 mismatches.
- Not recomputed: evidence recall (needs chunk text) and chance recall (needs per-document pools). Self-tests cover both.

Headline numbers at the default 400/60:
- **Readable answerable** (133 cases): doc recall@1 0.6554, @5 0.9261, @10 0.9925; MRR@10 0.8438; nDCG@5 0.8407; grounded 0.797.
- **No-answer false positives:** 8 of 15 (0.5333).
- **Unreadable queries:** 24, collapsing to 3 encodings; 22 answerable with doc recall@5 0.8182; 2 of 2 no-answer false positives.
- **All cases** (155 answerable): doc recall@1 0.5753, @5 0.9108; no-answer false positives 10 of 17 (0.5882).
- **Isolation:** 0 foreign hits with the tenant filter on; 109 cases would see a foreign or not-READY chunk without it (100 at 200/30).

**Cross-platform drift.** A fresh macOS arm64 run with the same code and model fingerprints:

| Config | Max score difference | Cases with a different top-10 order |
|---|---|---|
| 200/30 | 1.3e-3 | 30 |
| 400/60 | 1.3e-3 | 30 |
| 700/100 | 1.2e-3 | 29 |

At 400/60 on macOS, doc recall@1 is 0.6479 and @5 is 0.9336. This matches `docs/EVAL_REPORT.md` and `wiki/evaluations.md`.

## 4. Mutation testing (final code `3cb28e9`, exported)

| Run | Platform | Baseline | CAUGHT | SKIPPED | NOT_CAUGHT / ERROR / UNVERIFIED / BASELINE_FAILED | Tree |
|---|---|---|---|---|---|---|
| `20261225T074434Z-Darwin-arm64` | macOS host, Python 3.12.14 | PASS, 13 tests, 13.0 s | 17 | 1 (`score-drift`, Linux only) | 0 / 0 / 0 / 0 | clean; file hashes and git status unchanged |
| `20261225T074118Z-Linux-aarch64` | `devagent-gates:5a027a17db8a6bf9`, `--network none`, worktree read-only | PASS, 14 tests, 9.3 s | 18 | 0 | 0 / 0 / 0 / 0 | file hashes unchanged; git status unavailable (no `.git` mounted) |

About these two runs:
- Wall time for the mutations: 86.8 s on macOS, 97.9 s on Linux. Every copy was removed.
- Both report `source_digest` `acecb20b41a5312b2db84638e795a4f947f69b947d2a13db263ea0c656b9493a`. Recomputing it from `git archive 3cb28e9 api` gives the same value.
- Both report file hashes harness.py `39fbcad9380a`, mutations.py `fd10d5d5f8a6` and target test `917d2d4da2f6`. Neither report contains a local path.

Self-tests:
- 35 passed on the host, both alone and in the full suite.
- 35 passed in the sandbox.

Earlier evidence, kept as history:
- The 02:4x runs and `2026-12-25-verification.txt`, including the 19 of 19 break-check of the 32 earlier self-tests, describe the harness at `8904f2f`.
- Their `score-drift` used the rank-1 edit, which this review found mis-designed.
- Their `source_digest` cannot be recomputed from any commit, because the tree changed after those runs.

Evidence paths: `api/evals/results/mutation-runs/`.

Remaining limitations: `api/evals/mutation/README.md` § Limits.

## 5. Verification on `3cb28e9`

| Gate | Host (macOS arm64) | Linux aarch64 sandbox |
|---|---|---|
| Full API suite | PASS: 425 tests, 422 passed, 0 failed, 3 SKIPPED (strict score check, Linux only). Run against the isolated helix-e2e Postgres on :15432. | PASS: 425 passed, 0 skipped |
| Benchmark tests (in the suite) | PASS, strict check SKIPPED | PASS, strict check ran |
| Harness self-tests | PASS, 35 | PASS, 35 |
| Mutations | PASS: 17 CAUGHT, 1 SKIPPED | PASS: 18 CAUGHT |
| ruff check | PASS | PASS |
| ruff format --check | PASS, 155 files | PASS, 155 files |
| mypy | PASS: `app` 102 files; harness and self-tests 3 files | PASS: 102 files |
| Whitespace | PASS: `git diff --check 71436b1 HEAD` | — |
| Secret scan | PASS: gitleaks over the `71436b1..` commit range, read from the main repository object store (5 commits, 2.01 MB before this review's commits; repeated after the evidence commit), plus each staged tree | gitleaks runs in its own Linux container |
| E2E (Playwright) | SKIPPED: no web, API route or infrastructure file changed | SKIPPED, same reason |
| GitHub CI | UNVERIFIED: not run (no push) | — |

## 6. Review

Two fresh reviewers worked independently. They read the source and evidence directly and ran their own scripts.

**Review A** (whole branch): 0 CRITICAL, 0 HIGH, 1 MEDIUM, 8 LOW, 7 INFORMATIONAL as itemised. Its summary line said 7 LOW and 6 INFORMATIONAL.

| # | Severity | Finding | Outcome |
|---|---|---|---|
| A-M1 | MEDIUM | `score-drift` shifted the rank-1 score, which every platform cross-checks through `best_score`, so its "Linux only" SKIPPED was false and the real Linux-only gap went unprobed | **Fixed** (`c69cf1e`): the edit moved to rank 10. `test_score_drift_is_invisible_to_every_platform_free_check` first failed (UNVERIFIED), then passed. Linux catches the new edit. |
| A-L2 | LOW | A collect-only timeout or a truncated junit file aborted the whole run with no report | **Fixed** (`c69cf1e`): two new self-tests, each failing first |
| A-L3 | LOW | "differ by at most 0.017 on any recall" is false off the table | **Fixed** in `docs/EVAL_REPORT.md`. The 2026-12-24 PROGRESS entry keeps its wording, corrected in the new entry. |
| A-L4 | LOW | The readable Thai queries are readable only through digits and Latin words | **Fixed** in `docs/EVAL_REPORT.md`. The metric definition is unchanged. |
| A-L5 | LOW | The stale-file `expect` patterns do not pin the differing metric | **Accepted**: the baseline must pass and the edit is a known field |
| A-L6 | LOW | Off Linux, per-row MRR, nDCG and precision are not recomputed from the rankings | **Accepted**: the strict Linux test covers them. Strengthening is possible later. |
| A-L7 | LOW | The exported `source_digest` could not be recomputed from any commit | **Fixed by process**: final runs on a clean commit, exported in a separate commit; the digest reproduces from `git archive 3cb28e9 api` |
| A-L8 | LOW | Dataset and corpus are read with the platform default encoding | **Accepted and documented**: a fix in `benchmark.py` changes the code fingerprint and forces regenerating all three result files in the sandbox |
| A-L9 | LOW | SIGTERM and SIGHUP cleanup is untested | **Accepted and documented** in the README limits |
| A-INFO | INFO | Corpus byte count wrong | **Fixed** in `api/evals/README.md` |
| A-INFO | INFO | Threshold ≤ 0 semantics; pool fields computed over all rows; `HOME=/tmp` scrub; export through a dangling symlink; EVAL_REPORT status-line date; CI fetches an unpinned model revision | **Accepted**: no effect on committed numbers or results |

**Review B** (fix commit `c69cf1e`): 0 CRITICAL, 0 HIGH, 1 MEDIUM, 3 LOW, 2 INFORMATIONAL.

| # | Severity | Finding | Outcome |
|---|---|---|---|
| B-M1 | MEDIUM | The Linux evidence and PROGRESS describe the old rank-1 edit; the rank-10 edit had not run on Linux | **Resolved**: Linux runs on `c69cf1e` and `3cb28e9` catch it, and the new PROGRESS entry records it |
| B-L1 | LOW | The catalog docstring claimed every edit matches the historical record | **Fixed** (`3cb28e9`) |
| B-L2 | LOW | The Thai sentence overstated SKUs | **Fixed** (`3cb28e9`) |
| B-L3 | LOW | The score-drift self-test hard-coded its targets | **Fixed** (`3cb28e9`): it now lists every function that reads the committed files; an added reader fails it (checked) |
| B-INFO | INFO | The hang test did not pin which timeout fired | **Fixed**: it asserts "collection timed out" |
| B-INFO | INFO | `copytree`/`tree_digest` OSError and the `remove_copy` refusal still abort a run (pre-existing; never a false CAUGHT) | **Accepted** |

Severities were not changed from the reviewers' grades. No re-review followed `3cb28e9`. Its changes are covered by tests that pass on both platforms, and the reader guard was shown to fail on an added reader.

## 7. Remaining risks

- **Linux-only score check.** Committed scores reproduce byte for byte only on Linux aarch64. Elsewhere the strict test is SKIPPED, not passed. GitHub's x86_64 runner will report 3 SKIPPED.
- **CI model fetch.** CI downloads the model at its current upstream revision. If upstream changes, the every-platform `model_sha256` check fails CI, by design. Unverified, because nothing was pushed.
- **Assertion wording.** The harness depends on assertion messages. A reworded assertion gives UNVERIFIED, not a false CAUGHT.
- **Benchmark quality.** v2 is small and synthetic, labelled by one author. Thai is unreadable for the current embedding model (`docs/EVAL_REPORT.md` §5).

## 8. Proposed merge (information only; not run)

The merge needs the author's explicit approval. With it, from the main checkout on `m9-deploy-readiness`:

```bash
git merge --ff-only product-retrieval-dataset-v2
```
