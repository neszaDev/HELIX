# HELIX deployment feasibility

## Current status (2026-12-30)

HELIX has **no public deployment**. No provider has been selected or provisioned. The previous sections of this document are a preserved planning draft; they are not a current runbook and must not be used to create services. The free-tier assessment below replaces its earlier Vercel/Neon/Render recommendations.

### Product requirements versus current implementation

- The default `fake` model is offline and usable without an AI key. It produces deterministic test/demo responses, not general-purpose generative answers.
- Files and vectors currently live in PostgreSQL. Document extraction, chunking, and embedding run inside the upload request; there is **no background job queue or worker** yet.
- A warmed API process used about 312 MiB RSS in the local E2E stack. Its production Python environment occupied about 354 MiB and bundled embedding weights about 65 MiB. Those local measurements are indicative, not host load tests.
- Registration defaults to enabled, and the default session secret and cookie settings are development values. Any public instance needs explicit production values, registration/quota policy, HTTPS cookie configuration, and a reviewed secret rotation and backup plan.

### Free hosting assessment

| Option | Actual fit for HELIX | Key constraints |
| --- | --- | --- |
| Vercel Hobby + Supabase Free | Best managed candidate for the current Next.js + FastAPI shape, but not ready to deploy | Vercel Services are still Beta; Hobby includes 4 active CPU-hours, 360 GB-hours provisioned memory, 1M invocations, and 100 GB fast transfer. Function limits include 2 GB / 1 vCPU, 300 seconds, and a 500 MB uncompressed Python bundle. The measured API dependencies plus model already occupy roughly 419 MiB before application code/runtime packaging, so the bundle needs a real build-size check. Supabase Free offers 500 MB database, 500 MB shared RAM, 5 GB egress, and pauses inactive projects after a week. There is no current durable ingestion worker. |
| Render Free + external PostgreSQL | Not suitable for persistent public demo data | Free web compute is 512 MB and 0.1 CPU, sleeps after 15 idle minutes and takes about a minute to wake. Filesystem is ephemeral; free Postgres is 1 GB but expires after 30 days, has no backups, and there is no free background worker plan. |
| OCI Always Free VM | Closest technical match for the existing Compose topology, with operational/reliability caveats | Current allowance is 2 OCPU and 12 GB RAM (1,500 OCPU-hours and 9,000 GB-hours per month), 200 GB total block storage including boot disks, and 10 TB monthly outbound transfer. It can host Docker, PostgreSQL/pgvector, web/API, and a future worker on persistent disk. Oracle can reclaim an Always Free VM after seven days below its CPU/network/memory thresholds; regional capacity can be unavailable. Signup requires payment-card identity verification. It has no production SLA and requires host hardening, TLS, backups, monitoring, and maintenance. |

**Decision:** there is no currently verified managed free plan that meets all requirements, especially durable background processing and persistent data without operational risk. Do not deploy from this repository yet. The least disruptive candidate to prototype later is OCI Always Free running Compose, after an approved durable worker design and a measured ARM deployment test. Vercel + Supabase remains a possible managed alternative only if a Vercel Services build proves the Python bundle fits and ingestion gets a durable background execution path.

Current provider sources: [Vercel Hobby](https://vercel.com/docs/plans/hobby), [Vercel Function limits](https://vercel.com/docs/functions/limitations), [Vercel Services](https://vercel.com/docs/services), [Supabase pricing](https://supabase.com/pricing), [Supabase pause policy](https://supabase.com/docs/guides/platform/free-project-pausing), [Render free limits](https://render.com/docs/free), and [OCI Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).

### Release blockers

1. A durable document-processing job/worker path is not implemented. Choosing its queue and worker lifecycle changes the architecture, so it needs an explicit design approval before code changes.
2. Production environment values and controls must be selected and verified. Do not expose the app with development defaults.
3. A deployment target must pass a build/package-size test, persistence/restore exercise, cold-start test, and public workflow verification. None has run.
4. The CI workflow now watches pushes to both the default branch `m9-deploy-readiness` and `main`. Production deployment remains restricted to CI completions from `main` and is not configured.

---

## Historical planning draft (superseded; do not provision from below)

The original planning draft below used provider limits and deployment assumptions collected on 2026-12-21. It remains for history; those limits, features, and proposed steps have not all been revalidated.

## 1. Decision summary

| Concern | Primary | Fallback | Why (detail in research) |
|---|---|---|---|
| Frontend | Vercel Hobby (Next.js) | same | Best Next.js compatibility, no card, custom domains |
| Backend | Vercel Services (Beta): FastAPI in the same project | Render Free: Docker, rewrite from Next.js | The only card-free Python host with enough CPU and RAM; Render sleeps after 15 min (about 1 min wake) |
| Postgres + pgvector | Neon Free | same | No card, no 7-day pause (Supabase pauses), wakes in a few hundred ms |
| Object storage | Postgres `document_files` | same | Avoids the 4.5 MB body cap issue and one more provider (ADR-0008) |
| LLM | Groq Free (model rotation) | Ollama (local only) | Tool calling + strict JSON, no card; Gemini free terms exclude EEA/UK users |
| Embeddings | fastembed in-process | same | No quota (ADR-0007) |
| Background jobs | none (in-request) + GitHub Actions cron | same | Serverless-safe |
| DNS | Cloudflare (author confirmed) | — | Domain not chosen yet; provider URL until then |

**Free-tier limits that matter**
- Vercel Hobby: 4 active CPU-hours, 360 GB-hours of memory and 1M invocations a month. Exceeding any of them **pauses the whole project** until the next cycle. Functions cap at 300 s and 4.5 MB request bodies.
- Neon: 100 CU-hours and 5 GB egress a month, 1 GB storage. It suspends after 5 min idle.
- Groq: about 100 requests a day per model (plan attribution UNVERIFIED).
- Watch every one of these on the providers' usage pages (§7).

**Upgrade cost if a limit binds** (for information only; not planned):
- Vercel Pro is per seat. Neon Launch is usage-based. Groq Developer is pay-as-you-go.
- Any upgrade needs the author's explicit decision.

## 2. Environments and variables

| Variable | Local (`env/.env.example`) | Production (Vercel env, encrypted) | Notes |
|---|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://helix:helix@db:5432/helix` | Neon **pooled** URL, `sslmode=require` | Runtime |
| `DATABASE_URL_DIRECT` | same as above | Neon direct URL | Migrations and the checkpointer setup only |
| `SESSION_SECRET` | dev value | 32+ random bytes | HMAC pepper for token hashing |
| `APP_ORIGIN` | `http://localhost:3000` | `https://<project>.vercel.app`, then the custom domain | Cookies, CSRF origin check |
| `ALLOWED_ORIGINS` | empty | empty | Single origin (ADR-0005) |
| `COOKIE_SECURE` | `false` | `true` | |
| `LLM_PROVIDER` | `fake` or `ollama` | `groq` | |
| `LLM_MODEL`, `LLM_FALLBACK_MODELS` | `qwen3:4b` | `openai/gpt-oss-20b`, `qwen/qwen3.8-27b,openai/gpt-oss-120b` | Final default chosen by the eval |
| `GROQ_API_KEY` | empty | secret | Never exposed to the browser |
| `OLLAMA_BASE_URL` | `http://ollama:11434` | unset | |
| `EMBEDDING_MODEL`, `EMBEDDING_DIM` | `BAAI/bge-small-en-v1.5`, `384` | same | Must match the DB column |
| `CHUNK_TOKENS`, `CHUNK_OVERLAP`, `TOP_K`, `SIMILARITY_THRESHOLD` | 700, 100, 5, 0.35 | eval-selected | |
| `AGENT_MAX_ITERATIONS`, `AGENT_MAX_TOKENS_PER_RUN`, `TOOL_TIMEOUT_S`, `RUN_TIMEOUT_S` | 6, 12000, 10, 120 | same | |
| `QUOTA_RUNS_PER_DAY`, `GLOBAL_LLM_CALLS_PER_DAY` | 50, 10000 | 20 (demo), 250 | The global cap stays below the provider's free cap |
| `MAX_UPLOAD_MB`, `MAX_PDF_PAGES` | 4, 200 | 4, 200 | |
| `DEMO_MODE`, `REGISTRATION_ENABLED` | true, true | true, false | Public demo: no open registration (prevents quota abuse) |
| `API_ORIGIN` | `http://api:8000` | the deployment's own origin, same as `APP_ORIGIN` (primary) / Render URL (fallback) | Server components fetch `${API_ORIGIN}/api/v1/...` directly, so it must be set in both setups; Vercel's `/api` rewrite then routes it to the `api` service |
| `SENTRY_DSN` | unset | optional, free tier | Off by default |

GitHub Actions secrets (on the `production` environment, with the author as required reviewer): `NEON_DATABASE_URL_DIRECT`, `VERCEL_DEPLOY_HOOK_URL`, `BACKUP_PASSPHRASE`; repository secret `GROQ_API_KEY` (manual eval workflow only); repository variable `PRODUCTION_URL` (its absence keeps `deploy` and `maintenance` skipped).

## 3. One-time setup (primary), each step approved by the author first

1. **GitHub:** push the repo (public, so Actions minutes are free). Branch protection on `main` requires the CI gate.
2. **Neon:** create project `helix-ai` (region nearest to the audience), database `helix`, and run `CREATE EXTENSION vector;` (also covered by migration 0001). Copy the pooled and direct URLs.
3. **Groq:** create a free account and an API key. Check the real free limits on the console limits page, and record them in FREE_TIER_RESEARCH.md (they are currently UNVERIFIED).
4. **Vercel:**
   - Import the repo as one project. `vercel.json` declares two services (Beta): `web` (Next.js, root `./`) and `api` (FastAPI, root `api/`, entrypoint `app.main:app`, `maxDuration` 300 s, the Hobby maximum), with `/api/(.*)` rewritten to `api` before the `/(.*)` catch-all to `web`. The rewrite keeps the `/api` prefix, which matches the API's `/api/v1` routes.
   - Checked on 2026-12-22 against https://vercel.com/docs/services (updated 2026-12-16) and https://vercel.com/docs/services/config-reference (updated 2026-10-06); the file validates against https://openapi.vercel.sh/vercel.json (its `services` key is marked private). Docs say Services are in Beta on all plans, including Hobby.
   - Production deploys: `vercel.json` sets `git.deploymentEnabled.main: false`, so pushing `main` does not deploy. `deploy.yml` migrates, then calls a Vercel Deploy Hook (Project → Settings → Git → Deploy Hooks, branch `main`; store its URL as `VERCEL_DEPLOY_HOOK_URL`). Preview deployments of other branches stay on.
   - **Confirm before provisioning** (UNVERIFIED, not covered by the docs read): that a Deploy Hook still deploys `main` with `deploymentEnabled.main: false`; that server components reach the API with `API_ORIGIN` set to the deployment origin (the alternative is a Services binding); that `root: "./"` is accepted for a service at the repo root; that Python dependencies resolve from `api/pyproject.toml` + `uv.lock` (the docs name `pyproject.toml`); that fastembed + its ONNX model fit the 500 MB Python function size; what "Services are private by default" requires for a public demo; and that the per-request service pricing on https://vercel.com/docs/services/pricing never bills a Hobby account (Hobby must pause at limits, not charge). If any of these fails, use the Render fallback below.
   - Set the env vars from §2.
   - Leave function regions near Neon.
5. **Migrate and seed:** after CI passes on `main`, the GitHub Actions `deploy` workflow runs `alembic upgrade head` and `python -m app.cli.seed` against the Neon direct URL (secret `NEON_DATABASE_URL_DIRECT` on the `production` environment), then polls `${PRODUCTION_URL}/api/v1/health/ready` (repository variable `PRODUCTION_URL`) up to 10 times, 30 s apart.
6. **Showcase runs:** run `python -m app.cli.record_showcase` against Groq with the production database URL. It records the 3 chat suggestions as real runs in the demo org and flags them `is_showcase=true` only if all 3 complete.
7. **Verify:** work through the checklist in §6 on the `*.vercel.app` URL.

### Fallback setup (Render)
1. New Web Service from `docker/api.Dockerfile`, Free instance, health check `/api/v1/health`. Note whether a card is requested; if one is, stop and ask the author.
2. Set the same backend env vars. On Vercel, set `API_ORIGIN=https://<service>.onrender.com` and turn Services off, so that the `next.config.ts` rewrite handles `/api/*`.
3. Check that fastembed + LangGraph fit in 512 MB (`/health/ready` reports RSS); this is UNVERIFIED.

## 4. Custom domain with Cloudflare DNS (when the domain is chosen)

Placeholders only: `FRONTEND_DOMAIN=your-domain.com`. `API_DOMAIN` is **not needed**, because the API lives under `/api` on the same origin (ADR-0005). **No DNS record or nameserver is changed without explicit approval.**

1. Add the domain to Cloudflare (Free plan) if it isn't there already. Update the nameservers at the registrar only after approval.
2. In Vercel, go to Project → Domains and add `your-domain.com` and `www.your-domain.com`. Vercel shows the exact records it expects.
3. In Cloudflare DNS, add the records Vercel shows. Typically:
   - `www`: `CNAME` to the Vercel-provided target.
   - Apex: `CNAME` to the same target. Cloudflare flattens it; alternatively use the `A` record Vercel lists.
   - Set the proxy status to **DNS only** (grey cloud), so that Vercel issues and renews the TLS certificate and its edge is not double-proxied.
4. Wait for Vercel to show "Valid configuration" and a certificate (it uses Let's Encrypt automatically). Verify with `dig +short your-domain.com` and `curl -I https://your-domain.com` (look for the HSTS header).
5. Update `APP_ORIGIN=https://your-domain.com` and redeploy. Cookies are host-only, so there are no domain attributes to change.
6. Test sign-in, the CSRF-protected POST, SSE streaming, approval and replay on the new domain. Redirect `*.vercel.app` to the domain (Vercel domain redirect).

## 5. CI/CD

| Workflow | Trigger | Does |
|---|---|---|
| `ci.yml` | push / PR | lint, types, unit + integration tests (Postgres service), `next build`, Compose smoke, Playwright (`pnpm e2e`) against Compose with the `fake` LLM, gitleaks, then the single `ci-gate` job |
| `deploy.yml` | `CI` completed successfully for a **push** to `main` of this repository (never a fork PR); skipped until `PRODUCTION_URL` is set | migrate Neon (direct URL), idempotent seed, then trigger the Vercel Deploy Hook (auto-deploy of `main` is off, so code never runs ahead of its schema); bounded smoke test of `/api/v1/health/ready` |
| `eval.yml` | manual | `run_eval --suite full\|retrieval --pace-s N` against Groq (secret `GROQ_API_KEY`); results uploaded as an artifact, committed only through a reviewed PR |
| `maintenance.yml` | cron daily 03:00 UTC | `python -m app.cli.maintenance`: purge expired or idle sessions and counters older than 2 days, delete demo-org conversations idle over 24 h (and the tickets their runs created; showcase runs kept), re-seed; preceded by an AES-256 `gpg`-encrypted `pg_dump` artifact taken first (7-day retention, secret `BACKUP_PASSPHRASE`; pipe verified against Compose: decrypts and `pg_restore --list`s) |

Keep-alive is not needed: Neon resumes in under a second, and Vercel functions don't sleep.

## 6. Production verification checklist

Mirrors the master prompt §7. Each box is ticked only with evidence in PROGRESS.md.

- [ ] `GET /api/v1/health/ready` → 200 `{db:"ok", migrations:"head"}`
- [ ] Demo sign-in; cookies flagged `HttpOnly; Secure; SameSite=Lax`
- [ ] Upload a 1 MB PDF → READY; a `.exe` renamed to `.pdf` → rejected
- [ ] Policy question → streamed answer with a valid citation
- [ ] Order question → `get_order_status` in the trace
- [ ] Ticket request → approval gate → approve → exactly one ticket; repeat approve → 409 with the same ticket
- [ ] Data survives a redeploy (Neon)
- [ ] Quota exhaustion (forced via env cap = 1) → ReplayBanner → replay works
- [ ] No secrets in the client bundle (`grep` the `.next` output for key prefixes), and `env/*.example` contains placeholders only
- [ ] Vercel, Neon and Groq usage pages show $0 and no card on file

## 7. Monitoring and cost guard

- Check weekly: Vercel Usage (CPU-hours, GB-hours), Neon (CU-hours, storage), Groq console (requests/day). The `/settings` AI page shows the app's own counters.
- The app enforces `GLOBAL_LLM_CALLS_PER_DAY` and per-user quotas, so a traffic spike exhausts the app's budget before the provider's.

## 8. Rollback

| Change | Rollback |
|---|---|
| App code | Vercel → Deployments → previous → "Promote to Production" (instant). Or revert the commit, and CI redeploys |
| Migration | Every migration has a `downgrade()`. Run `alembic downgrade -1` with the direct URL, **after** rolling the app back. Destructive migrations ship in two steps: expand, then contract |
| Data | Neon point-in-time restore within the free history window, or restore the latest encrypted `pg_dump` artifact |
| Services Beta breaks | Switch to the Render fallback (§3) |
| Groq unavailable | Set `LLM_PROVIDER` to a non-live state; the app runs in replay mode |
