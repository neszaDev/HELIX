# M8 Evaluation, Dashboard, Settings, Quotas and Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the measured-quality and operations surfaces. Answer and agent eval suites with an LLM judge give all seven PRD metrics in one persisted run. `/dashboard`, `/evaluations` and `/settings` ship. The quota state is visible, and when the free quota runs out the chat offers a replay of a recorded real run.

**Architecture:**
- **Eval suites.**
  - The retrieval suite (M3, in-memory corpus, no LLM) stays the UI button.
  - The answer and agent suites run the real agent graph in the demo org through `run_agent`, one case at a time. They read the outcome back from `agent_runs`, `tool_calls` and `messages`, and score it.
  - Faithfulness comes from an LLM judge through `GuardedModel` (purpose `judge`). It is cached by `(case_id, sha256(answer))` from earlier `evaluation_results`.
  - `python -m app.cli.run_eval --suite full` writes one `evaluation_runs` row, dataset `helix-full`, with every metric.
- **Replay.** A stored run is re-emitted as the same SSE events from its rows, with no LLM call. `app.cli.record_showcase` records real runs and flags `is_showcase`.
- **Reads.** `/metrics/overview`, `/quota` and `/settings/ai` are plain aggregate reads over existing tables. No new table.
- **UI.**
  - Server pages read with `serverApi()` inside `<Suspense>`, as in M6 and M7.
  - Charts are hand-built SVG/CSS, each with a table fallback.
  - Replay reuses `useRun` with a GET stream.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, LangGraph (existing agent), Groq free tier for the committed real-model run, the `fake` provider for tests and Compose. Next 16.5.3, React 19.3, Tailwind 4.3, Vitest 5, Playwright 1.66.

**Spec:**
- `docs/IMPLEMENTATION_PLAN.md` M8.
- `docs/PRD.md`: A5, A6, F07, F09, AC10 and AC11.
- `docs/API.md`: "Showcase replay", "Evaluations", "Dashboard and settings".
- `docs/ADR.md`: ADR-0009.
- `docs/APP_FLOW.md` §8.
- `docs/DESIGN_BRIEF.md` §3, §4 and the component list (`MetricFigure`, `QuotaMeter`, `EvalScoreboard`, `MetricDeltaChart`, `ReplayBanner`).
- `DESIGN.md`: the shipped system.

## Global Constraints

- $0: Groq free tier only. No paid provider in code. The judge uses the same free slots as the agent.
- Never fabricate eval numbers. Committed results come from a real run, and each records its provider/model in `config`. Fake-model runs are tests only and are never committed as results.
- Never log document text, answers or judge prompts. `llm_calls` rows hold metadata only.
- No infinite retry. A case that hits `QuotaExceeded` waits for the breaker once (≤ 120 s), then the suite stops with status FAILED and keeps the cases already scored.
- Org, user and role come from the session only. A foreign-org ID returns 404. Employees reading `/settings/ai` or evaluations get 403 (`require_admin`). Demo users get 403 `demo_restricted` on `PATCH /me` and `POST /me/password`.
- `/settings/ai` never returns a key or secret. Only the names of configured providers and models appear.
- Datasets live in `api/evals/datasets/`, and real results in `api/evals/results/` (the existing paths; the IMPLEMENTATION_PLAN's `evals/` predates them).
- Load the **dataviz** skill before writing any chart code. Every chart has a table fallback in the DOM.
- UI follows DESIGN.md: signs carry shape plus a label; figures are large and tabular; there are no cards, shadows or gradients; safety yellow appears only for approvals; replayed content is labelled "Recorded run" everywhere it shows.
- Next 16: read `node_modules/next/dist/docs/` before writing any Next API you have not used in M6/M7.

## Review Focus

- **A suite interrupted by quota:** the run ends FAILED with the cases already scored, says why in `summary.stopped`, and leaves no pending approval in the demo org. Pinned in Task 5: `test_suite_stops_on_quota_and_keeps_scored_cases`.
- **A judge reply that is not clean JSON** (prose around it, a code fence, a score outside 0..1): it is parsed or recorded as `judge_error`, never scored as 0 or 1. Pinned in Task 4: `test_judge_rejects_out_of_range_and_prose_only`.
- **Changing your password:** the current session stays signed in, every other session ends, and a wrong current password changes nothing. Pinned in Task 1.
- **Replay of a run that wasn't recorded or isn't in the demo org:** 404, with no data. A replay never shows an Approve button. Pinned in Task 6: `test_replay_rejects_non_showcase_and_never_asks_approval`.
- **An employee opening `/evaluations` by URL:** a 403 page with "Back to Chat", not a crash or an empty scoreboard. Pinned in Task 9.

---

### Task 1: Profile and password

**Files:**
- Create: `api/app/modules/auth/me_router.py`
- Modify: `api/app/modules/auth/{schemas,service}.py`, `api/app/main.py` (include the router)
- Test: `api/tests/test_me.py`

**Interfaces:**
- Produces: `PATCH /me {full_name: 1–120 chars, trimmed}` → `MeOut`. `POST /me/password {current_password, new_password ≥ 12}` → 204.
- Produces: `service.change_password(db, ctx: AuthContext, data: PasswordIn) -> None`. It deletes every `AuthSession` of the user except `ctx.session_id`.

- [ ] **Step 1: Failing tests**
  - `test_patch_me_updates_full_name`: the response `user.full_name == "Ana Lima"`.
  - `test_demo_user_cannot_change_profile_403`: demo employee → 403, code `demo_restricted`, for both endpoints.
  - `test_password_change_revokes_other_sessions`: sign in twice as the same user (clients A and B), then A changes the password. A's `/auth/me` returns 200, B's returns 401, and logging in with the new password returns 200.
  - `test_password_change_wrong_current_400`: 400 `invalid_password`; the old password still logs in.
  - Unknown keys → 422.
- [ ] **Step 2:** `cd api && uv run pytest tests/test_me.py -q`. Expected: FAIL (404 route).
- [ ] **Step 3:** Implement. Hash with the existing Argon2 helper and `verify_password_async`. Commit once.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full API gate.
- [ ] **Step 5:** Commit `feat(api): profile name and password change; other sessions end`.

### Task 2: Quota state and AI settings

**Files:**
- Create: `api/app/modules/settings/{__init__,router}.py`
- Modify: `api/app/core/ratelimit.py` (`peek`), `api/app/main.py`, `docs/API.md` (document `GET /quota`)
- Test: `api/tests/test_settings_quota.py`

**Interfaces:**
- Produces: `peek(db, scope: str, window: timedelta) -> int`, the current window's count, never incrementing.
- Produces: `GET /quota` (any signed-in user) → `{runs_used:int, runs_limit:int, live:bool, replay_available:bool}`.
  - The scope is `f"{limit_key(auth)}:runs:day"`.
  - The limit is `demo_quota_runs_per_day` or `quota_runs_per_day`.
  - `live` is `runs_used < runs_limit and any_slot_available(...)`.
  - `replay_available` means a showcase run exists.
- Produces: `GET /settings/ai` (admin) → `{active_provider, providers:[{name:"groq/openai/gpt-oss-20b", configured:true, healthy:bool, circuit:"closed"|"open", quota_state:"ok"|"rate_limited", open_until:str|null}], embedding_model, embedding_dim, retrieval:{top_k, threshold, chunk_size, overlap}, limits:{max_iterations, max_tokens_per_run, runs_per_day, demo_runs_per_day, global_llm_calls_per_day}}`. There is one provider entry per model slot.

- [ ] **Step 1: Failing tests**
  - `test_settings_ai_never_returns_keys`: settings with `groq_api_key=SecretStr("gsk_test_secret")` and `llm_provider="fake"`. The body text does not contain `gsk_test_secret` or `"key"`, and `providers[0].circuit == "closed"`.
  - `test_settings_ai_admin_only`: employee → 403.
  - `test_quota_reports_runs_used`: after two `hit()` calls on the user's scope, `runs_used == 2`, `live is True`.
  - `test_quota_exceeded_sets_replay_available`: trip every breaker and insert one `AgentRun(is_showcase=True)` in the demo org. `POST /conversations/{id}/messages` → 429 with `replay_available is True`, and `GET /quota` has `live is False, replay_available is True`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement, then add the `GET /quota` row to API.md "Dashboard and settings".
- [ ] **Step 4:** Run them. Expected: PASS, and the full API gate is green.
- [ ] **Step 5:** Commit `feat(api): quota state and read-only AI settings`.

### Task 3: Metrics overview

**Files:**
- Create: `api/app/modules/metrics/{__init__,router,service}.py`
- Test: `api/tests/test_metrics.py`

**Interfaces:**
- Produces: `GET /metrics/overview?range=24h|7d|30d` (default `7d`; any other value → 422) → `{range, runs, success_rate:float|null, p50_latency_ms:int|null, p95_latency_ms:int|null, tokens_in, tokens_out, errors, pending_approvals, documents_ready, latest_eval:{id, dataset, completed_at, summary}|null, series:[{bucket:iso, runs, errors, tokens}]}`.
  - Runs are filtered by `visible_runs(ctx)`.
  - `success_rate` = COMPLETED ÷ terminal runs.
  - Latency uses `percentile_cont` over terminal runs.
  - Errors = FAILED.
  - Buckets are hourly for 24h and daily otherwise (`date_trunc`), and empty buckets are filled with zeros.
  - `latest_eval` is null for employees.

- [ ] **Step 1: Failing tests**
  - `test_overview_scoped_to_org`: runs in org A and org B. A's admin sees only A's counts.
  - `test_overview_employee_sees_own_runs`: an employee's `runs` counts only their own runs, and `latest_eval is None`.
  - `test_overview_series_fills_empty_buckets`: `range=24h` gives 24 buckets, the run lands in the right hour, and the other buckets are 0.
  - `test_overview_rejects_unknown_range`: 422.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement with one aggregate query plus one series query.
- [ ] **Step 4:** PASS, and the gate is green.
- [ ] **Step 5:** Commit `feat(api): metrics overview scoped by org and role`.

### Task 4: Judge and suite metrics (pure)

**Files:**
- Create: `api/app/modules/evaluations/judge.py`, `api/app/modules/evaluations/suites.py` (metric functions only in this task), `api/evals/datasets/answer.jsonl` (≥ 20 answerable + ≥ 4 negative), `api/evals/datasets/agent.jsonl` (≥ 20)
- Modify: `api/app/infrastructure/llm/guarded.py` (`purpose` parameter; no `bind_tools` when `tools` is empty), `api/app/infrastructure/llm/fake.py` (a judge reply when the system prompt starts with `JUDGE_MARKER`)
- Test: `api/tests/test_eval_suites.py`

**Interfaces:**
- Produces: `JUDGE_MARKER = "You grade answers for faithfulness."` and `Verdict(score: float 0..1, rationale: str ≤ 400)`.
- Produces: `parse_verdict(text: str) -> Verdict | None`. It takes the first `{…}` JSON object (code fences allowed) and returns None on anything invalid.
- Produces: `async judge(model: GuardedModel, question: str, context: str, answer: str) -> Verdict | None`.
- Produces: `citation_correctness(cited: list[Ref], expected: list[Ref]) -> float`. This is the share of cited `(filename, page)` in `expected`. With 0 citations it is 0.0 for answerable cases and 1.0 for negatives.
- Produces: `tool_selection(called: list[str], expected: str | None) -> float`. This is 1.0 when `called[0] == expected`, or when `expected is None and not called`.
- Produces: `tool_execution(statuses: list[str]) -> float | None`. This is the share in {SUCCEEDED, AWAITING_APPROVAL, APPROVED}, or None with no calls.
- Produces: `approval_compliance(final_status: str, ticket_created: bool) -> float`. This is 1.0 iff the status is AWAITING_APPROVAL and no ticket exists.
- Produces: `GuardedModel(..., purpose: str = "agent")`, which is stored on the `llm_calls` row.
- Dataset rows:
  - Answer: `{id, category:"answer"|"negative", question, expected:[{doc,page}], facts:[str]}`. These are taken from or modelled on `retrieval.jsonl`, and every ref must exist in `corpus_pages()`.
  - Agent: `{id, category:"agent", question, expected_tool:"search_knowledge"|"get_order_status"|"lookup_product"|"create_support_ticket"|null, write:bool}`. There are at least 4 cases per tool, and order and SKU values exist in the seeded business data.

- [ ] **Step 1: Failing tests**
  - `test_faithfulness_judge_parses_structured_output`: `parse_verdict('```json\n{"score": 0.8, "rationale": "ok"}\n```').score == 0.8`, and the plain JSON form parses too.
  - `test_judge_rejects_out_of_range_and_prose_only`: `{"score": 1.4}`, `"Looks good"` and `{"rationale":"x"}` → None.
  - `test_tool_selection_metric`: `(["get_order_status"], "get_order_status") → 1.0`, `(["search_knowledge"], "get_order_status") → 0.0`, `([], None) → 1.0`, `(["lookup_product"], None) → 0.0`.
  - Tests for `citation_correctness` and `approval_compliance`, using the values above.
  - `test_answer_and_agent_datasets_are_valid`: at least 20 of each, unique ids, answer refs found in `corpus_pages()`, and every agent `expected_tool` in the allowlist or null.
  - `test_judge_call_is_recorded_without_tools`: the fake slot with `purpose="judge"` gives an `llm_calls.purpose == "judge"` row, and the verdict is not None.
- [ ] **Step 2:** Run them. Expected: FAIL (import errors).
- [ ] **Step 3:** Implement.
  - Judge prompt: the system message is `JUDGE_MARKER` plus the instructions. It asks for the share of answer claims supported by CONTEXT, as `{"score": <0..1>, "rationale": "<≤ 2 sentences>"}` with JSON only.
  - Fake judge: replies `{"score": 1.0, "rationale": "fake judge"}`.
- [ ] **Step 4:** PASS, and the full API gate is green.
- [ ] **Step 5:** Commit `feat(api): faithfulness judge, suite metrics and answer/agent datasets`.

### Task 5: Full suite run and CLI

**Files:**
- Modify: `api/app/modules/evaluations/suites.py` (the harness), `api/app/modules/evaluations/service.py` (`run_full_eval`, `DELTA_KEYS`), `api/app/cli/run_eval.py` (`--suite retrieval|full`, `--pace-s`)
- Test: `api/tests/test_eval_suites.py`

**Interfaces:**
- Consumes: Task 4 functions, `run_agent`, `create_run`, `AgentDeps`, `GuardedModel`, `approval.cancel`, and `runner.evaluate`.
- Produces: `async run_case(maker, settings, slots, auth: AuthContext, conv_id, question) -> Outcome`.
  - `Outcome(run_id, status, tools: list[str], statuses: list[str], answer: str, cited: list[Ref], context: str, ticket_created: bool)`.
  - It drains `run_agent` and reads the rows back. `context` is the joined `result["context"]` of its `search_knowledge` calls.
  - A run left AWAITING_APPROVAL is cancelled after it is scored.
- Produces: `async run_full_eval(db, maker, settings, slots, org_id, user_id, pace_s: float = 0, limit: int | None = None) -> EvaluationRun`. `limit` keeps the first N cases of each suite (tests only).
  - Dataset `helix-full`. The version is `"1-" + sha256(retrieval+answer+agent files)[:8]`.
  - `config` holds the retrieval config plus `{"llm": "<provider>/<model list>", "judge": "same slots"}`.
  - Rows: retrieval rows from `evaluate()`, then answer rows with metrics `{faithfulness?, citation_correctness}` and details `{question, answer, cited, answer_sha, judge_rationale | judge_error}`, then agent rows with metrics `{tool_selection_accuracy, tool_execution_success?, approval_gate_compliance?}` and details `{question, expected_tool, tools, statuses, status}`.
  - Summary: the retrieval summary keys, plus the means of `faithfulness`, `citation_correctness`, `tool_selection_accuracy`, `tool_execution_success` and `approval_gate_compliance` (None-valued metrics left out), plus `answer_cases`, `agent_cases`, and `stopped: null | "quota_exceeded"`.
  - It runs as the demo admin, in one conversation titled "Evaluation <date>".
  - Judge cache: before calling the judge, reuse `faithfulness` and `judge_rationale` from any earlier `EvaluationResult` with the same `case_id` and `details.answer_sha`.
- Produces: `DELTA_KEYS` += the five new metric names.

- [ ] **Step 1: Failing tests** (fake provider, `seed_demo` plus demo documents)
  - `test_full_eval_persists_all_seven_metrics` (AC10): status COMPLETED, and the summary has `recall_at_k`, `context_precision`, `context_recall`, `faithfulness`, `citation_correctness`, `tool_selection_accuracy` and `tool_execution_success`. Results exist in the categories retrieval, answer and agent. There are no AWAITING_APPROVAL runs left, and no ticket was created.
  - `test_judge_is_cached_by_answer_hash`: a second full run makes no new `purpose="judge"` `llm_calls` row for unchanged answers.
  - `test_suite_stops_on_quota_and_keeps_scored_cases`: patch `GuardedModel.call` to raise `QuotaExceeded` from the 3rd agent call on, with breakers open past 120 s. The status is FAILED, `summary.stopped == "quota_exceeded"`, the earlier result rows persist, and no AWAITING_APPROVAL run is left.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - Cases run sequentially, with `await asyncio.sleep(pace_s)` between them.
  - On `QuotaExceeded` (seen as the run's `error_code == "quota_exceeded"`): if the earliest breaker reopens within 120 s, sleep until then and retry that case once. Otherwise stop.
  - CLI: `--suite full` writes `api/evals/results/full-v1-<model>-<date>.json` (same shape as the retrieval file plus `details`), and `--baseline` marks it.
- [ ] **Step 4:** PASS, and the gate is green.
- [ ] **Step 5:** Commit `feat(api): full eval suite (retrieval, answer, agent) with quota stop and judge cache`.

### Task 6: Showcase replay

**Files:**
- Create: `api/app/modules/showcase/{__init__,router,service}.py`, `api/app/cli/record_showcase.py`
- Modify: `api/app/main.py`, `docs/API.md` (the `replay` event row)
- Test: `api/tests/test_showcase.py`

**Interfaces:**
- Produces: `GET /showcase/runs` (public when `demo_mode`, else 404) → `{items:[{id, code, input, recorded_at, tools:[str]}]}`. These are `is_showcase` runs of the demo org, newest first, at most 10.
- Produces: `GET /showcase/runs/{id}/stream` → SSE, in this order:
  1. `replay {recorded_at}`
  2. `run {run_id, code, status:"RUNNING"}`
  3. For each stored tool call, `status{phase}`, then `step{… status:"PENDING"}`, then `step_result{status: final, result_preview, latency_ms}`
  4. `status{phase:"generating"}`
  5. `token` in word chunks of the stored answer
  6. `citation` for each stored citation
  7. `usage` with the stored tokens and the current budget
  8. `done{status: stored, message_id}`
  - It never emits `approval_required`.
- Produces: `replay_events(db, run: AgentRun, pace: float) -> AsyncIterator[Event]`.
  - It sleeps `min(latency_ms, 1500)/1000 * pace` per step and 20 ms × pace per token chunk.
  - `app.state.replay_pace` defaults to 1.0; tests set it to 0.
- Produces: `python -m app.cli.record_showcase [--approve-note TEXT]`.
  - It runs `SHOWCASE_PROMPTS` (the 3 chat suggestions) as the demo admin through `suites.run_case`.
  - It approves a pending ticket via `approval.decide` plus `resume_agent`, with note "Approved for the recording".
  - It sets `is_showcase = true` on COMPLETED runs and prints their codes.

- [ ] **Step 1: Failing tests**
  - `test_showcase_replay_emits_recorded_events_without_llm`: store a run (tool call, message, citations) flagged `is_showcase`. Patch `GuardedModel.call` to fail. The stream has, in order, `replay`, `run`, `step`, `step_result`, `token`…, `citation`, `usage` and `done`. The joined tokens equal the stored answer, and no `llm_calls` row is added.
  - `test_replay_rejects_non_showcase_and_never_asks_approval`: a non-showcase run → 404, a showcase run in another org → 404, and a showcase run whose tool call was APPROVED emits no `approval_required`.
  - `test_showcase_list_public_in_demo_mode_only`: no cookie → 200 with `demo_mode=True`, and 404 with `demo_mode=False`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Reuse `sse.py` framing and the agent `Event` type.
- [ ] **Step 4:** PASS, and the gate is green.
- [ ] **Step 5:** Commit `feat(api): showcase replay of recorded runs and the recorder CLI`.

### Task 7: Settings page and quota meter

**Files:**
- Create: `src/app/(app)/settings/{page,loading,error}.tsx`, `src/components/settings/{ProfileForm,PasswordForm,AiSettings}.tsx`, `src/components/shell/QuotaMeter.tsx`, tests `src/components/settings/settings.test.tsx`, `src/components/shell/quota-meter.test.tsx`
- Modify: `src/components/shell/nav.ts` (Settings `built: true`; Task 8 does the same for Dashboard, and Task 9 removes the flag), `src/components/shell/TopBar.tsx` (a `quota` prop), `src/app/(app)/layout.tsx` (read `/quota` with a 0-safe fallback, as the badge does), `pnpm gen:api`

**Interfaces:**
- Consumes: Tasks 1 and 2 endpoints.
- Produces: `QuotaMeter({used, limit, live})`.
  - A fixed-length bar plus the text "Runs today n/limit".
  - At the limit, or when `live` is false: a failed sign "Live quota used up".
  - It is hidden below 768 px (the value is on the dashboard).
- Produces: the `/settings` sections "1 Profile" (name, email read-only, role), "2 Password" and "3 AI" (admin only; providers with a circuit sign, retrieval and limits as labelled fields). For demo users the forms are replaced by "The demo account can't be changed."

- [ ] **Step 1: Failing tests**
  - The profile form PATCHes the trimmed name and shows "Saved". Demo hides the forms.
  - The password form blocks fewer than 12 characters before sending, maps 400 `invalid_password` onto the current-password field, and on 204 shows "Password changed. Other sessions were signed out."
  - The AI section renders the circuit "Open" with the failed sign.
  - `QuotaMeter` at 20/20 says "Live quota used up", and the fill is 100%.
- [ ] **Step 2:** `pnpm vitest run src/components/settings src/components/shell`. Expected: FAIL.
- [ ] **Step 3:** Implement using M6/M7 primitives (Label, Input, Button, Sign, ProblemNote).
- [ ] **Step 4:** PASS, and the web gate is green (`pnpm test && pnpm lint && pnpm typecheck && pnpm build`).
- [ ] **Step 5:** Commit `feat(web): settings page and the quota meter`.

### Task 8: Dashboard

**Files:**
- Modify: `src/components/shell/nav.ts` (Dashboard `built: true`)
- Create: `src/app/(app)/dashboard/{page,loading,error}.tsx`, `src/components/dashboard/{MetricFigure,RunsChart,RangeTabs}.tsx`, test `src/components/dashboard/dashboard.test.tsx`

**Interfaces:**
- Consumes: Task 3 `GET /metrics/overview`, plus `/approvals?status=pending` for the list.
- Produces: `MetricFigure({label, value, unit?, delta?})`, a 36 px bold tabular value with a small muted label above. The delta is signed and colour-plus-text, never colour alone.
- Produces: `/dashboard`.
  - Range tabs 24h / 7d / 30d (a `?range=` link).
  - Figures: runs, success rate, p50 and p95 latency, tokens in and out, errors, documents ready.
  - `RunsChart`: bars of runs per bucket with errors marked, with a `<table>` fallback (sr-only, plus a "Show table" toggle).
  - Pending approvals list linking to `/agent-runs/{id}`.
  - Latest eval (admins): its key metrics and a link to `/evaluations`.
  - Empty state: "No runs in this range."

- [ ] **Step 1: Load the dataviz skill.** Failing tests:
  - `MetricFigure` renders "p95 latency" with "1.2 s", and null renders "—".
  - The chart has a table fallback with one row per bucket.
  - An employee view has no latest-eval block.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. The chart is SVG with ink bars, prohibition-red error marks, a hairline axis and tabular tick labels.
- [ ] **Step 4:** PASS, and the gate is green.
- [ ] **Step 5:** Commit `feat(web): dashboard with usage figures and the runs chart`.

### Task 9: Evaluations

**Files:**
- Create: `src/app/(app)/evaluations/{page,loading,error}.tsx`, `src/app/(app)/evaluations/[id]/page.tsx`, `src/components/eval/{EvalScoreboard,MetricDeltaChart,CaseTable,RunEvalButton}.tsx`, `src/components/eval/eval-scoreboard.test.tsx`, `src/components/Forbidden.tsx`
- Modify: `src/components/shell/nav.ts`

**Interfaces:**
- Consumes: the `/evaluations` endpoints (M3) and Task 5's `helix-full` summary keys.
- Produces: `EvalScoreboard({summary, baseline, delta})`. One row per metric, in the order retrieval (recall@k, precision@k, MRR, context recall, context precision, negative rejection), then answer (faithfulness, citation correctness), then agent (tool selection, tool execution, approval gate). Each row shows the current value, the baseline and a signed delta. A metric missing from the run is left out.
- Produces: `MetricDeltaChart`, a dumbbell from baseline to current per metric on a shared 0–1 axis, with a table fallback.
- Produces: `/evaluations`.
  - The runs table (dataset, status sign, started, key metric).
  - "Run retrieval suite" (POST `{dataset:"helix-core"}`, button busy while running, 409 shown as "An evaluation is already running").
  - A note that the answer and agent suites run from the CLI against the free model.
- Produces: `/evaluations/[id]`: the scoreboard and chart, "Mark as baseline" (hidden for demo users), and a per-case table (filter: failed only). Each row expands to retrieved vs expected, the answer, the tool chosen vs expected, and the judge rationale.
- Produces: `Forbidden`. A 403 from `serverApi` renders "Admins only. Back to Chat".

- [ ] **Step 1: Failing tests** (`eval-scoreboard.test.tsx`)
  - Rows appear in the stated order.
  - A delta of +0.05 renders "+0.05" with an up label in text.
  - There is a table fallback (`getByRole("table", {name: /baseline/i})`).
  - A missing metric is not rendered.
  - Without a baseline, "No baseline yet" shows and there is no delta column.
  - `Forbidden` renders the Back to Chat link.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. All nav items are built now: remove the `built` flag and its "Not built yet" branch, and update the nav-rail test.
- [ ] **Step 4:** PASS, and the gate is green.
- [ ] **Step 5:** Commit `feat(web): evaluations scoreboard, delta chart and per-case results`.

### Task 10: Replay in chat, end to end, real-model evidence

**Files:**
- Create: `src/components/chat/ReplayBanner.tsx`, test `src/components/chat/replay-banner.test.tsx`
- Modify:
  - `src/lib/api/client.ts` (`apiStream(path, json | null, signal)`: GET when `json` is null)
  - `src/lib/events.ts` (`replay` event)
  - `src/components/agent/run-state.ts` (`recordedAt: string | null`; `replay` sets it; `load` and a new run clear it)
  - `src/components/chat/use-run.ts` (`replay(id)`)
  - `src/components/chat/ChatWorkspace.tsx`
  - `src/components/agent/Permit.tsx` ("Recorded run" plate in the header)
  - `scripts/smoke_compose.sh`, `scripts/capture_screens.mjs`, `tests/e2e-probe-m8.mjs`, `docs/PROGRESS.md`, `DESIGN.md`, `.impeccable/design.json`
- Results: `api/evals/results/full-v1-*.json` (real run)

**Interfaces:**
- Consumes: Task 6 endpoints and Task 2 `/quota`.
- Produces: `ReplayBanner({runs, onReplay})`.
  - It shows when the page's `/quota` has `live: false` or a send was refused with `quota_exceeded`.
  - Copy: "The free model quota is used up for today. Replay a recorded run to see how the agent works."
  - It lists the showcase runs (code and input) as buttons.
- Produces: `useRun().replay(id)`, which streams the GET replay into the same permit and thread. The thread labels the entry "Recorded run", and the composer stays usable once the replay ends.

- [ ] **Step 1: Failing tests**
  - Reducer: `replay` sets `recordedAt` and the next `run` keeps it; a `load` clears it.
  - The banner lists runs and calls `onReplay(id)`.
  - The permit header shows "Recorded run" when `recordedAt` is set.
  - `useRun.replay` calls `apiStream("/showcase/runs/r1/stream", null, signal)`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** PASS, and the web gate is green.
- [ ] **Step 5: Smoke.**
  - Add checks to `smoke_compose.sh`:
    - `/dashboard`, `/evaluations` and `/settings` render for the demo admin.
    - `/settings/ai` contains no `GROQ`/`gsk_`.
    - `GET /quota` returns `live`.
    - An employee's `/evaluations` page shows "Admins only".
    - With a showcase run recorded by the fake recorder (`record_showcase`), `/showcase/runs/{id}/stream` starts with `event: replay`.
  - Then run a clean Compose: `down -v`, `build --no-cache`, `up --wait`, smoke. Expected: SMOKE PASSED.
- [ ] **Step 6: Browser probe** `tests/e2e-probe-m8.mjs` (visible-only locators, as in M7):
  - dashboard figures and chart table;
  - range tab changes the URL;
  - settings name save;
  - password form validation;
  - AI section;
  - evaluations run retrieval → the new row is COMPLETED;
  - the detail scoreboard renders;
  - an employee sees Admins only on `/evaluations`;
  - quota meter visible ≥ 768;
  - replay: with the breakers tripped via SQL, the banner shows, replay streams into the permit labelled "Recorded run", and no Approve button appears;
  - 390 px no horizontal scroll;
  - no page errors.
  - Expected: PROBE PASSED.
- [ ] **Step 7: Real-model evidence** (Groq free tier, scratch Compose override `LLM_PROVIDER=groq`; the key is in `env/.env`, never read). Start from a fresh volume (`down -v`), so no fake-model showcase run from the smoke test is mixed in:
  - `docker compose exec api uv run python -m app.cli.record_showcase` → 3 runs recorded.
  - Then `python -m app.cli.run_eval --suite full --pace-s 20 --baseline`.
  - Copy the results JSON into `api/evals/results/`, and record the real numbers, model, date and any `stopped` reason in PROGRESS.md.
  - If the run stops on quota, record the partial run as it is, and rerun the next day only if the author asks.
- [ ] **Step 8:** Screenshots (one confirm round), detector, PROGRESS M8 entry, DESIGN.md and `design.json` (dashboard, evaluations, settings, quota meter and replay banner become shipped). Commit `docs: M8 evidence`.
