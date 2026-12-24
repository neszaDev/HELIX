# LLM providers, quota and retries

Sources: `api/app/infrastructure/llm/{factory,guarded,breaker}.py`, `docs/ADR.md` ADR-0009, `docs/PROGRESS.md` (M4, M8, M9, 2026-12-23 entries), runs `df57d3a6` and `699c4b68`.

## How a model call works

- `build_slots` reads `LLM_PROVIDER` (`fake`, `groq`, `ollama`), `LLM_MODEL` and `LLM_FALLBACK_MODELS` into ordered slots. Groq clients run with `max_retries=0`: retries are decided here, not in the SDK.
- `GuardedModel.call` tries each slot whose breaker is closed, in order:
  - **429** before any output: trip the slot's breaker until `Retry-After` seconds, or until the next UTC midnight when there is no header, then try the next slot. All slots open, or the global daily call cap (`global_llm_calls_per_day`) spent, raises `QuotaExceeded`. The agent turns that into `stop: quota_exceeded`, never a paid fallback.
  - **Tool call rejected by the provider** (`tool_use_failed`, before any text): retry the same slot once with the provider's reason as a system message. Second rejection fails the call.
  - **Dropped connection** (`APIConnectionError`, httpx `ConnectError`/`RemoteProtocolError`, exact class names) before any text reached the user: retry once. Timeouts (`APITimeoutError`) are not retried.
  - Anything else: recorded as `ERROR` with the exception's class name, re-raised; the run fails with `internal_error`. A run that fails with `internal_error` or `run_timeout` also stores an assistant message ("The run failed. Try again." / "The run took too long and was stopped.", no citations), so a reloaded conversation shows a reply. An `interrupted` run (shutdown) stores none. A failure message is also part of later turns' history.
- Breakers live in the `llm_breakers` table (`provider`, `model`, `open_until`, `reason`). `select model, open_until from llm_breakers` tells you when a model is usable again.

## What Groq's free tier actually did (2026-12-22/23)

- Short `Retry-After` (seconds to about a minute) is the per-minute token limit; pacing fixes it. `--pace-s 3` tripped it within 4 answer cases; `--pace-s 20` did not.
- Long `Retry-After` (about 15 to 40 minutes) appeared after heavy use the same day and behaves like a rolling daily token budget. In `df57d3a6`, `gpt-oss-20b` was blocked for most of the run and `gpt-oss-120b` carried about 93K tokens before it too was blocked. Later that day an agent-only run (`699c4b68`) got about 9.5K tokens before both were blocked again.
- Groq checks tool arguments against the JSON schema itself. A `lookup_product` call with SKU `'C2TE S1'` failed the pattern `^[A-Z]{2,4}-\d{3,5}$` and came back as `groq.APIError: Tool call validation failed` instead of reaching our tool node. Hence the one-shot retry above.
- Groq sometimes drops the connection mid-run (`Server disconnected without sending a response`). Hence the connection retry.
- The judge uses the same slots as the agent, so it competes for the same budget.

## Local alternatives tried

- Ollama `qwen3:4b` in Docker on the dev Mac ran CPU-only: 40 to 120 s per call, and it never called a tool (PROGRESS M4). Not usable for the agent.

## Switching providers locally

Never read or write `env/.env` (it holds the key). Put the provider settings in a Compose override file kept outside the repo:

```yaml
services:
  api:
    environment:
      LLM_PROVIDER: groq
      LLM_MODEL: openai/gpt-oss-20b
      LLM_FALLBACK_MODELS: openai/gpt-oss-120b
```

`docker compose -f docker-compose.yml -f <override> up -d --wait api` switches; `docker compose up -d --wait api` returns to `fake`. Code changes need `--build`, or the container keeps the old image (a `--suite agent` "invalid choice" error on 2026-12-23 was exactly that).
