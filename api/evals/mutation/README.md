# Retrieval benchmark mutation harness

The retrieval benchmark tests (`tests/test_retrieval_benchmark.py`) guard the committed v2
results. This harness checks the guards: it makes 18 small, deliberate regressions and confirms
that the test written for each one fails, and fails for that reason. It is a local tool. It is
**not** part of CI.

## Run it

From `api/`, with the API environment installed (`uv sync`). Postgres is not needed:

```bash
uv run python -m evals.mutation.harness run                    # all 18 mutations
uv run python -m evals.mutation.harness run --only threshold boundary-gt
uv run python -m evals.mutation.harness list                   # the catalog
```

The command prints the counts and the report path. A full run takes 1–3 minutes, because every
target test loads the embedding model in a fresh process.

The exit code is 0 only when all of these hold:

- at least one mutation is `CAUGHT`;
- none is `NOT_CAUGHT`, `ERROR`, `UNVERIFIED` or `BASELINE_FAILED`;
- the checkout is unchanged.

`SKIPPED` alone never makes a run pass (`--only score-drift` on macOS exits 1), and it is
never counted as caught.

## What one run does

1. **Baseline.** The harness copies `api/` to a fresh temporary directory
   (`<tmp>/helix-mutation-*/api`). It leaves out `.venv`, caches and `.env*` at any depth, plus
   the model cache (`api/models`) and `evals/mutation/reports`, each at its own place only. It
   refuses to run if the temp directory is inside the source. In the copy it checks five things:
   - the benchmark module imports from the copy, not from the checkout;
   - every target test exists;
   - each committed result file's `code_sha256` matches the copy's code;
   - every target runnable on this platform passes;
   - so do `test_committed_result_matches_this_benchmark` and
     `test_committed_summaries_reconcile_with_their_cases`, which compare the dataset, code,
     model, settings and versions of all three committed result files.

   If any check fails or errors, no mutation runs, and every mutation is reported as
   `BASELINE_FAILED`, with the problem in the report.
2. **Each mutation, one at a time.**
   - The harness makes a new copy and applies exactly one edit. An edit refuses a symlinked
     file, or one that resolves outside the copy.
   - It checks that the edit changed exactly the files the mutation declares.
   - It runs a collect-only pass of the test file, then only the target tests, and parses the
     JUnit XML. pytest's own temporary directories (`--basetemp`) stay inside the copy's root.
   - Finally it deletes the copy. Copies are deleted in a `finally` block, so they are also
     removed after an exception, Ctrl-C, SIGTERM or SIGHUP. Only a directory with the harness
     prefix, directly under the system temp directory, can be deleted.
3. **Proof that the checkout was not touched.** Every file under `api/` is hashed before and
   after the run, with the same exclusions as the copy. When git metadata is present,
   `git status --porcelain` is compared too.

The harness never runs `git checkout` or `git reset`, and never writes to the checkout. The
only exception is `evals/mutation/reports/`, which is git-ignored. Test processes get a minimal
environment: `PATH`, `HOME`, `TMPDIR`, `PYTHONPATH` (pointing at the copy), `MODELS_DIR` and
`PYTHONHASHSEED=0`. Nothing else is inherited. Inside a copy, the settings `env_file`
(`<tmp>/env/.env`) does not exist, so `env/.env` is never read. Target tests run with
`--noconftest -p no:randomly -o addopts=`, at pytest's default verbosity. That removes the
Postgres fixture, which none of the targets uses, keeps the test order fixed, and keeps the
assertion diffs short.

## Statuses

| Status | Meaning |
|---|---|
| `CAUGHT` | All of these hold: a target failed through an `AssertionError` (or pytest's `Failed` from `pytest.raises`); the failure was raised in the target test file; pytest exited 1; and pytest's assertion explanation (its `E` lines, never the printed test source) matches the mutation's `expect` pattern. |
| `NOT_CAUGHT` | Every target test passed with the mutation applied, and pytest exited 0. The guard has a hole. |
| `BASELINE_FAILED` | The unmodified copy was not clean, so the mutation did not run. |
| `SKIPPED` | The mutation needs another platform. It was not run, and it is **not** caught. |
| `ERROR` | The harness or the run went wrong. This covers an edit that did not apply, a symlinked target, a wrong file changed, a missing target test, a collection or import failure, a failure that is not an assertion (for example `ModuleNotFoundError`), an assertion raised outside the target test (in app code), an unexpected pytest exit code, or a timeout. |
| `UNVERIFIED` | A target failed, but its explanation does not match `expect`, or it was skipped on a platform that should run it. The failure cannot be attributed to the mutation. |

## Platforms

`score-drift` shifts the rank-10 committed score of one case by 1e-4. Only
`test_committed_scores_reproduce_exactly` can see that change, and that test runs on Linux
aarch64 only, where the committed scores were made. Rank 1 would not do: every platform checks
each row's `best_score` against its rank-1 score, so a rank-1 shift fails
`test_committed_summaries_reconcile_with_their_cases` on macOS too.
`test_score_drift_is_invisible_to_every_platform_free_check` keeps it that way. (Until
2026-12-25 the edit shifted rank 1; the historical record shows the reconcile test catching it
on macOS.) Elsewhere the mutation is reported as
`SKIPPED`, with its reason. A macOS run therefore shows 17 `CAUGHT` and 1 `SKIPPED`, never 18
`CAUGHT`.

To run every mutation, Linux-only ones included, use the devagent-gates image. Run it with no
network, the worktree mounted read-only and a writable reports directory:

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=1024m \
  --user "$(id -u):$(id -g)" --mount type=bind,src="$PWD",dst=/work,readonly \
  --mount type=bind,src=/path/to/out,dst=/out \
  --workdir /work/api --env HOME=/tmp --env TMPDIR=/tmp --env UV_CACHE_DIR=/tmp/uv \
  --env PYTHONDONTWRITEBYTECODE=1 \
  devagent-gates:<tag> uv run --offline python -m evals.mutation.harness run --reports-dir /out
```

The image has no git metadata for a worktree, so the report records the commit and git status
as `unavailable`. The report's `source_digest` (a hash over every file it hashes) and
`harness_files` (per-file hashes of the harness, the catalog and the target test file) still
tie the run to the exact code.

## Reports

Each run writes `<run-id>.json` (machine-readable) and `<run-id>.md` (for reading) to
`evals/mutation/reports/`, which is git-ignored. The run id is the UTC time to the second plus
the platform. A report records:

- the commit, branch and git status;
- `source_digest` and `harness_files`;
- the platform, Python and library versions;
- the baseline: tests, outcomes, result-file digests and fingerprints;
- for each mutation: the exact change, the files modified in its copy, the target tests, the
  command, the exit code, the outcome and assertion explanation of each test (first 400
  characters), the duration, the status with its reason, and whether its copy was removed;
- the counts per status.

Temporary paths in a report appear as `<tmp>`.

To put a report you have reviewed into the repository, export it:

```bash
uv run python -m evals.mutation.harness export evals/mutation/reports/<run-id>.json evals/results/mutation-runs
```

`export` checks that both the JSON and Markdown files exist, copies them, and refuses to
overwrite an existing file. Reviewed runs are kept in `evals/results/mutation-runs/`.

**Historical evidence:** `evals/results/retrieval-v2-mutation-check.txt` is the 2026-12-25
record, made by a scratch script before this harness existed. That script is not in the
repository. How faithfully the catalog matches it:

- **Verifiable from that file.** The 10 text replacements and 2 field edits (`numpy` to
  `2.5.4`, `model_sha256` to zeros) are textually identical.
- **Copied from the scratch script.** The other 6 edits have only a description in the record.
  Their code was copied from the script: the appended comment, the two-step `code-root-missing`,
  the metric flip, the score shift and the ranking swap.
- **Classification differs.** The script counted any failure of the target as caught. Under
  this harness's rules, its `unreadable-no-answer-dropped` result was a `TypeError`, not an
  assertion. On Linux, the script called the strict test directly; the harness runs it through
  pytest.

Do not overwrite that file; export new runs beside it.

## Add a mutation

Append a `Mutation` to `MUTATIONS` in `mutations.py`:

- `id`: stable and unique.
- `description`, and `rationale`: why it would matter if it survived.
- `files`: every file the edit changes, relative to `api/`. A run whose edit changes anything
  else is an `ERROR`.
- `apply`: `Sub(rel, old, new, count)` for a text replacement, where `old` must occur exactly
  `count` times. Use `EditJson(name, fn, what)` for a committed result file; it refuses a file
  that does not round-trip byte for byte. Any other function takes `(copy, run_py)` and returns
  a description of the change.
- `tests`: pytest node ids in `tests/test_retrieval_benchmark.py`. A node without `[...]`
  selects every parameter.
- `expect`: a regex over the assertion explanation. To write it, run `--only <id>` with a
  placeholder pattern; the report's `outcomes` show the explanation. Anchor the pattern to the
  diff line that names the regression (for example `Differing items:\n{'threshold': 0.6} != …`),
  not a word that also appears in unrelated failures. If the explanation is too short to
  attribute (for example `assert 3 == 2`), add an assertion message to the test.
- `platform`: `None`, or a `platform.system()-platform.machine()` tag such as `Linux-aarch64`.

Then confirm that the report shows `CAUGHT`, and run the self-tests:
`uv run pytest tests/test_mutation_harness.py`.

## Limits

- Not in CI. GitHub's x86_64 runner could only run the 17 mutations that are not tied to a
  platform.
- Mutations run one at a time; there is no parallel mode.
- `--noconftest` means a target that needs a conftest fixture (for example the database) fails
  with `ERROR`, not `CAUGHT`. None of the 18 targets needs one.
- Outcomes are matched by test name, so two target files with the same test name would collide.
  All targets are in one file today.
- `expect` patterns depend on pytest's explanation format and on the test's assertion
  messages. If either changes, the result is `UNVERIFIED`, not a false `CAUGHT`; update the
  pattern from the report.
- The baseline runs every target together in one pytest process; each mutation runs only its
  own targets. A target that passed only after its siblings would not be checked alone. None of
  today's targets shares state that way, and `expect` still has to match.
- Two runs started in the same second write the same report name; the later one replaces the
  earlier.
- The model cache (`MODELS_DIR`) is shared read-only by every copy and is not hashed. The model
  loads with `local_files_only`.
- SIGTERM and SIGHUP exit through the copy's `finally`, but no self-test sends a signal. An
  interrupt during `rmtree` itself can leave a `helix-mutation-*` directory in the temp dir.
- The child environment has no `LANG` or `LC_*`. The benchmark reads its Thai dataset with the
  platform default encoding, which is UTF-8 on macOS and in the image (Python 3.12).
- `source_digest` hashes every file under `api/`, the exported reports in
  `evals/results/mutation-runs/` included, so it matches the tree of the commit the run was made
  on, not a later commit that adds the export.
