# HELIX AI: free-tier hosting research

## Reassessment (2026-12-30)

This current summary supersedes the provider recommendations in the historical 2026-12-21 research below. It is a feasibility review only; no service was provisioned.

### Measured HELIX footprint and requirements

- The warmed local API used about **312 MiB RSS** during E2E activity. This is one local sample, not a peak-load measurement.
- The production API container held about **354 MiB** of Python environment and **65 MiB** of embedding model files. A Vercel bundle therefore starts around **419 MiB before application/runtime packaging**; its 500 MB uncompressed Python function limit must be verified with an actual deployment build.
- Uploaded files and vectors currently live in PostgreSQL. Ingestion runs synchronously within the upload request; the code has no queue or background worker.
- The fake provider remains the zero-key default. It is deterministic and does not provide general-purpose language generation.

### Current options

| Provider path | Current published allowance | HELIX fit and failure mode |
| --- | --- | --- |
| **Vercel Hobby + Supabase Free** | Vercel: 4 active CPU-hours, 360 GB-hours memory, 1M function invocations, 100 GB fast transfer; Python functions 2 GB / 1 vCPU, max 300 seconds, 500 MB uncompressed. Supabase: 500 MB database, 500 MB shared RAM, 5 GB egress; inactive projects may pause after a week. | Closest managed match for Next.js + Python API, but Services are Beta and Python package size is close to the limit. Supabase data persists through normal inactivity pausing, but the project may need waking. A durable worker still needs implementation and a compatible free execution service. Exceeding Hobby allowances can pause Vercel features; no usage overage should be assumed safe. |
| **Render Free + PostgreSQL elsewhere** | Web: 512 MB RAM, 0.1 CPU, 750 free instance-hours per workspace monthly; sleeps after 15 minutes idle and typically takes about one minute to wake. Free local filesystem is ephemeral. Free Render Postgres: 1 GB, expires after 30 days, no backups. | Not suitable for durable demo data or a background worker. The measured API already uses about 312 MiB after warm activity, leaving limited headroom on 512 MB. Render has no free background worker plan. |
| **OCI Always Free VM running Compose** | 2 OCPU and 12 GB RAM total (1,500 OCPU-hours and 9,000 GB-hours monthly), 200 GB combined boot/block storage, five volume backups, and 10 TB outbound data per month. | Can host current containers and PostgreSQL/pgvector on persistent disk, and has room for a worker after a design change. Oracle may reclaim instances under its seven-day idle criteria; host capacity is not guaranteed. Signup requires card-based identity verification, and the VM has no production SLA. It is the closest technical match but carries infrastructure and reliability work. |
| **Hugging Face Spaces Docker** | CPU Basic is listed as 2 vCPU / 16 GB RAM / 50 GB non-persistent disk, but current docs say Docker or Gradio compute Spaces require a paid plan to create. | Not a zero-dollar option for this Docker app under current account terms. The instance sleeps after about 48 hours of inactivity on free CPU hardware, and disk is not persistent. |

The OCI allowance above is enough for one 2-OCPU, 12-GB VM for a 30-day month (about 1,440 OCPU-hours and 8,640 GB-hours), with little allowance left. Its idle-reclamation policy, home-region availability, and manual operations make it a prototype candidate rather than a production recommendation. Oracle states that signup uses a payment card for identity checks; it may place a temporary authorization hold.

### Recommendation

No managed free-tier combination has been verified to satisfy the current requirements together: reliable public availability, persistent PostgreSQL data, current Python/embedding packaging, and durable background ingestion. Do not deploy yet. First decide and approve a durable worker/queue architecture; then prototype OCI Compose or verify Vercel/Supabase package limits without creating billable resources.

### Official sources checked

- [Vercel Hobby allowances](https://vercel.com/docs/plans/hobby), [Function limits](https://vercel.com/docs/functions/limitations), [Services](https://vercel.com/docs/services), [Services pricing and limits](https://vercel.com/docs/services/pricing)
- [Supabase pricing](https://supabase.com/pricing), [Free project pause policy](https://supabase.com/docs/guides/platform/free-project-pausing), [pgvector extension](https://supabase.com/docs/guides/database/extensions/pgvector)
- [Render free services and Postgres limits](https://render.com/docs/free), [Render compute plans](https://render.com/docs/compute-plans)
- [OCI Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [OCI signup FAQ](https://www.oracle.com/cloud/free/faq/)
- [Hugging Face Spaces overview](https://huggingface.co/docs/hub/spaces-overview), [Spaces pricing](https://huggingface.co/pricing)

---

## Historical research (2026-12-21; superseded above)

Researched 2026-12-21 from official provider pages only. Every number links to the page it came from. Pages change without notice: re-check before launch.

**Hard rule: $0/month.** Categories used below:

- **Permanent free**: a free plan that has no card and no end date.
- **Free + card**: a free allowance that needs a card or a billing account on file. It is flagged.
- **Credits**: a one-off or monthly dollar credit. It is flagged.
- **Trial**: time-limited, or labelled "trial". It is flagged.

**UNVERIFIED** means the official page did not state the fact, or the fetched pages contradicted each other.

Scores run 1–5, where 5 is best. Score columns: **Z** zero cost, **T** technical fit, **P** persistence, **S** security, **R** reliability, **E** ease, **D** custom domain, **X** demo experience. A dash (–) means not applicable.

---

## 1. Frontend (Next.js App Router)

| Provider | Category | Free limits (cited) | Sleep / cold start | Custom domain | Restrictions / upgrade trigger |
|---|---|---|---|---|---|
| **Vercel Hobby** ([plan](https://vercel.com/docs/plans/hobby), [functions](https://vercel.com/docs/functions/limitations)) | Permanent free, no card | 100 GB Fast Data Transfer, 1M invocations, 4 Active-CPU-hrs, 360 GB-hrs provisioned memory per month. Function max 300 s. Memory fixed at 2 GB / 1 vCPU. Request body 4.5 MB. Streamed responses are exempt from the 4.5 MB response cap. | No sleep. Per-instance cold starts only. | Yes, 50 domains per project. | ToS §4: "only use the Services under a Hobby plan for your personal or non-commercial use" ([terms](https://vercel.com/legal/terms)). The terms do not define "commercial". Going over any allowance pauses the team (`503 DEPLOYMENT_PAUSED`). It does not resume on its own; you wait 30 days or move to Pro ([usage](https://vercel.com/docs/functions/usage-and-pricing)). Hobby teams cannot change function memory. External-rewrite proxy timeout is 120 s max ([limits](https://vercel.com/docs/limits)). |
| **Cloudflare Workers + OpenNext** ([limits](https://developers.cloudflare.com/workers/platform/limits/), [pricing](https://developers.cloudflare.com/workers/platform/pricing/), [OpenNext](https://opennext.js.org/cloudflare)) | Permanent free; card requirement UNVERIFIED | 100,000 requests/day. **10 ms CPU per request**. 128 MB memory. 64 MiB uncompressed worker size. 100 MB request body. No duration limit for HTTP. | None (isolates) | Yes | OpenNext supports Next.js 16 and the latest minor of 15, including Route Handlers. Whether App Router SSR plus auth fits in 10 ms CPU is UNVERIFIED and is the main risk. Requests past the daily cap return Error 1027. |
| **Cloudflare Pages** ([limits](https://developers.cloudflare.com/pages/platform/limits/)) | Permanent free | 500 builds/month, 20,000 files, 25 MiB per asset, 100 custom domains per project. Functions count against the Workers quota (same 10 ms CPU). | None | Yes | A full Next.js app still runs on Workers, so Pages adds nothing over Workers + OpenNext. |

| Score | Z | T | P | S | R | E | D | X |
|---|---|---|---|---|---|---|---|---|
| Vercel Hobby | 5 | 5 | – | 4 | 4 | 5 | 5 | 5 |
| CF Workers + OpenNext | 5 | 3 | – | 4 | 4 | 3 | 5 | 4 |
| CF Pages | 5 | 2 | – | 4 | 4 | 3 | 5 | 4 |

---

## 2. Backend (FastAPI + SSE + LangGraph + pypdf)

| Provider | Category | Compute / limits (cited) | Sleep / cold start | Persistence | Custom domain | Verdict |
|---|---|---|---|---|---|---|
| **Vercel Services: FastAPI on Python runtime** ([services](https://vercel.com/docs/services), [FastAPI](https://vercel.com/docs/frameworks/backend/fastapi), [limits](https://vercel.com/docs/functions/limitations)) | Permanent free (Hobby). Services is **Beta, "available on all plans"**. | Same Hobby pool as the frontend. 300 s max. 2 GB / 1 vCPU. Python bundle up to 500 MB uncompressed. Body 4.5 MB. `StreamingResponse` is documented. Waiting on the LLM does not count as Active CPU, but provisioned memory keeps counting. Vercel Queues is included on Hobby: first 1,000,000 ops ([queues](https://vercel.com/docs/queues/pricing)). | Per-instance cold start | Ephemeral; use the DB | Same domain as Next.js through a `vercel.json` rewrite (`/api/(.*)` to FastAPI) | **Best fit**: one project, one domain, no card. |
| **Hugging Face Spaces (Docker)** ([overview](https://huggingface.co/docs/hub/spaces-overview), [docker](https://huggingface.co/docs/hub/spaces-sdks-docker), [custom domain](https://huggingface.co/docs/hub/spaces-custom-domain), [PRO](https://huggingface.co/pro)) | **NOT free.** "Gradio and Docker Spaces run on compute and require a paid plan to create: PRO" ($9/month). Static Spaces stay free. | CPU Basic: 2 vCPU, 16 GB RAM, 50 GB non-persistent disk. Free of hourly cost, but needs PRO. | Sleeps when unused on free hardware. Exact timeout UNVERIFIED. | Disk lost on restart. Storage Bucket needed. | **PRO / Team only** | **Rejected**: breaks $0. |
| **Render Free** ([free](https://render.com/docs/free), [pricing](https://render.com/pricing), [vs Vercel](https://render.com/docs/render-vs-vercel-comparison)) | Free tier. Card is **UNVERIFIED / conflicting**: marketing says "no card", while staff on the community forum say a card may be requested for anti-abuse. | 512 MB RAM, 0.1 CPU. 750 instance-hrs per workspace per month. 5 GB bandwidth on the Hobby workspace. HTTP responses up to 100 min. SSE not mentioned (UNVERIFIED). | Spins down after **15 min** idle. Spin-up about **1 min**. | None; FS lost on spin-down | Yes: 2 included on Hobby | Fallback candidate. Free Postgres **expires after 30 days**, so do not use it. |
| **Koyeb Free Instance** ([instances](https://www.koyeb.com/docs/reference/instances), [FAQ](https://www.koyeb.com/docs/faqs/pricing)) | **Free + card**: "We require a credit card to prevent fraud and abuse". Verified with a $29 pre-authorization hold. | 512 MB RAM, 0.1 vCPU, 2 GB SSD. One per org. Frankfurt or Washington only. "should not be used for production". | Scales to zero after **1 h** without traffic | No volumes | 10 free custom domains per the FAQ. Whether the free instance gets them is UNVERIFIED. | Flagged (card). |
| **Fly.io** ([pricing](https://docs.fly.io/about/pricing)) | **Free + card + credits**: Free plan is $5 of usage per month. "All organizations … require a credit card on file". $1 starting credit with no card. | Up to 3 Machines, 5 GB volumes, 1 member | Configurable | Volumes (5 GB) | Yes | Flagged (card; dollar credit, not a resource allowance). |
| **Google Cloud Run** ([pricing](https://cloud.google.com/run/pricing), [free tier](https://docs.cloud.google.com/free/docs/free-cloud-features)) | **Free + billing account**: "A Google Cloud billing account is required to access the Google Cloud Free Tier". The Free Trial needs a card. | Request-based billing: 180,000 vCPU-s, 360,000 GiB-s, 2M requests, 1 GB egress from North America per month | Scale to zero | None | Not checked (UNVERIFIED) | Flagged (billing account). Overage bills the card. |
| **Cloudflare Workers Python** ([packages](https://developers.cloudflare.com/workers/languages/python/packages/), [limits](https://developers.cloudflare.com/workers/platform/limits/)) | Permanent free | Pure-Python or PyEmscripten packages only. FastAPI is the docs' own example. LangGraph and pypdf on Pyodide: UNVERIFIED. "WebAssembly support for Python packages is still in early stages". **10 ms CPU per request** on Free. | None | None | Yes | **Rejected**: 10 ms CPU cannot run an agent loop or PDF extraction. |

| Score | Z | T | P | S | R | E | D | X |
|---|---|---|---|---|---|---|---|---|
| Vercel Services (FastAPI) | 5 | 4 | 2 | 4 | 3 | 4 | 5 | 4 |
| HF Spaces Docker | 1 | 4 | 2 | 3 | 3 | 4 | 1 | 2 |
| Render Free | 4 | 4 | 1 | 4 | 3 | 4 | 4 | 2 |
| Koyeb Free | 3 | 3 | 1 | 4 | 3 | 4 | 3 | 3 |
| Fly.io | 2 | 4 | 4 | 4 | 4 | 3 | 5 | 4 |
| Cloud Run | 2 | 5 | 1 | 5 | 5 | 3 | 3 | 4 |
| CF Workers Python | 5 | 1 | – | 4 | 3 | 2 | 5 | 1 |

---

## 3. Database (PostgreSQL + pgvector)

| Provider | Category | Limits (cited) | Sleep | Pooling | Verdict |
|---|---|---|---|---|---|
| **Neon Free** ([pricing](https://neon.com/pricing), [plans](https://neon.com/docs/introduction/plans), [scale-to-zero](https://neon.com/docs/introduction/scale-to-zero)) | Permanent free, "no credit card required" | 1 GB storage per project (20 GB across projects). 100 CU-hrs per project per month (about 400 h at 0.25 CU). Autoscale to 2 CU. 5 GB egress per project. pgvector on every plan. | Suspends after **5 min** idle (cannot disable). Reactivates "within a few hundred milliseconds". No permanent pause is described. | Not on the plans page (UNVERIFIED) | **Pick.** Going over compute or egress suspends the project until next month; data is kept. |
| **Supabase Free** ([pricing](https://supabase.com/pricing), [connect](https://supabase.com/docs/guides/database/connecting-to-postgres), [pgvector](https://supabase.com/docs/guides/database/extensions/pgvector)) | Free plan. Card requirement not stated (UNVERIFIED). | 500 MB DB per project. 2 active projects. 5 GB egress. Shared CPU, 500 MB RAM. **No backups.** pgvector can be enabled; whether Free has it is not stated (UNVERIFIED). | **Paused after 1 week of inactivity.** Restore steps UNVERIFIED. | Shared pooler (Supavisor) is IPv4: session mode on port 5432, transaction mode on 6543. Direct connection is **IPv6-only** on Free. | Good, but the 7-day pause hurts a demo that recruiters open at random times. |
| Render Postgres Free ([free](https://render.com/docs/free)) | Free | 1 GB. **Expires after 30 days**, then a 14-day grace period. | – | – | Rejected. |
| Koyeb Postgres Free ([pricing](https://koyeb.com/pricing)) | Free + card (see Koyeb above) | "Free 5h": 0.25 vCPU, 1 GB RAM, 1 GB storage. Scales to zero. pgvector UNVERIFIED. | Scales to zero | – | Rejected (card; 5 h compute). |

pgvector caps ([README](https://github.com/pgvector/pgvector)): `vector` holds up to 16,000 dims, but an **HNSW index supports at most 2,000 dims** (`halfvec` supports 4,000). Gemini's default 3072-dim output cannot be HNSW-indexed as `vector`.

| Score | Z | T | P | S | R | E | D | X |
|---|---|---|---|---|---|---|---|---|
| Neon Free | 5 | 5 | 4 | 4 | 4 | 5 | – | 4 |
| Supabase Free | 5 | 5 | 3 | 4 | 3 | 5 | – | 3 |

---

## 4. Object storage (PDF/TXT ≤10 MB)

| Option | Category | Limits (cited) | Notes |
|---|---|---|---|
| **Vercel Blob (Hobby)** ([pricing](https://vercel.com/docs/vercel-blob/usage-and-pricing)) | Permanent free | 1 GB storage. 10,000 simple ops. 2,000 advanced ops. 10 GB transfer per month. Over a limit: "you lose access to Blob and must wait 30 days … You won't incur overage charges." | **Client uploads** go browser to Blob directly, which bypasses the 4.5 MB function body cap. Same account as the app. |
| Supabase Storage Free ([pricing](https://supabase.com/pricing), [limits](https://supabase.com/docs/guides/storage/uploads/file-limits)) | Free | 1 GB. Max 50 MB per file on Free. | Signed direct uploads not confirmed on the fetched page (UNVERIFIED). Subject to the project pause. |
| Cloudflare R2 ([pricing](https://developers.cloudflare.com/r2/pricing/), [get started](https://developers.cloudflare.com/r2/get-started/)) | **Free + subscription checkout.** "You need a Cloudflare account with an R2 subscription … Complete the checkout flow". Card on file: not stated on the page (UNVERIFIED), but expected. | 10 GB-month, 1M Class A ops, 10M Class B ops, free egress. Standard storage class only. | **$0 is achievable but not guaranteed.** Usage above the allowance bills the card automatically. Acceptable only if a card on file is acceptable; it breaks the no-card spirit. Not needed here. |
| Postgres `bytea` (Neon) | Free (counts toward the 1 GB) | 10 MB × ~20 docs ≈ 200 MB | Works, but uploads through a Vercel function are capped at 4.5 MB, so 4.5–10 MB files need chunking. Fallback only. |

| Score | Z | T | P | S | R | E | D | X |
|---|---|---|---|---|---|---|---|---|
| Vercel Blob | 5 | 5 | 4 | 4 | 4 | 5 | – | 5 |
| Supabase Storage | 5 | 4 | 3 | 4 | 3 | 4 | – | 4 |
| Cloudflare R2 | 3 | 4 | 5 | 4 | 5 | 3 | 5 | 4 |
| Postgres bytea | 5 | 3 | 4 | 4 | 4 | 4 | – | 4 |

---

## 5. AI inference (chat + tool calling + structured output + embeddings)

| Provider | Category | Free limits (cited) | Tool calling / structured output | Embeddings | Data terms |
|---|---|---|---|---|---|
| **Groq Free** ([rate limits](https://console.groq.com/docs/rate-limits), [models](https://console.groq.com/docs/models), [tool use](https://console.groq.com/docs/tool-use), [structured](https://console.groq.com/docs/structured-outputs), [data](https://console.groq.com/docs/your-data)) | Permanent free. A card is asked for only when upgrading to Developer ([billing FAQ](https://console.groq.com/docs/billing-faqs)). | Table shown under the "Free Plan Limits" tab: `openai/gpt-oss-120b`, `gpt-oss-20b` and `qwen/qwen3.8-27b` each get **10 RPM, 100 RPD, 8K TPM, 200K TPD**. The page text also calls these "base limits for the Developer plan", so which plan they belong to is UNVERIFIED; check the console limits page. `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` limits are not listed (UNVERIFIED). | "All models hosted on Groq support tool use". Strict `json_schema`: gpt-oss-20b/120b, qwen3.8-27b, muse-spark-open. No parallel tool calls on gpt-oss. | **None** | "By default, Groq does not retain customer data for inference requests". Logs may be kept up to 30 days for abuse. Training use: UNVERIFIED. |
| **Google Gemini API Free** ([pricing](https://aistudio.google.com/docs/pricing), [rate limits](https://aistudio.google.com/docs/rate-limits), [embeddings](https://aistudio.google.com/docs/embeddings), [terms](https://aistudio.google.com/docs/terms)) | Permanent free | Flash and Flash-Lite input and output are "Free of charge". **Per-model RPM/RPD for text and embedding models appear only in AI Studio (UNVERIFIED).** "Specified rate limits are not guaranteed". | Yes. Exact feature matrix not fetched (UNVERIFIED). | `gemini-embedding-2` (8,192 tokens) and `gemini-embedding-001` (2,048 tokens). Default **3072** dims, flexible 128–3072, recommended 768/1536/3072. Free. | Free tier is **"Used to improve our products: Yes"**, and human reviewers may read I/O. "Do not submit sensitive, confidential, or personal information". **"You may use only Paid Services when making API Clients available to users in the EEA"**, Switzerland or the UK. Users must be 18+. |
| Hugging Face Inference Providers ([pricing](https://huggingface.co/docs/inference-providers/pricing)) | **Not free**: free users get "None" monthly credits and must buy credits. PRO gets $2/month. | – | – | – | Rejected. |
| Mistral ([tier](https://docs.mistral.ai/deployment/ai-studio/tier)) | **Not free for API**: Free mode has "no API usage". Requests fail with HTTP 402 until pay-as-you-go or Pro. | – | – | `mistral-embed` dims: not fetched | Rejected. |
| Cohere ([rate limits](https://docs.cohere.com/docs/rate-limits)) | **Trial key, flagged** | Chat 20 RPM. Embed 2,000 inputs/min. **1,000 API calls/month total.** | Yes | Yes (dims not fetched) | Production-use restriction on the trial key: not stated on the page (UNVERIFIED). Rejected: 1,000 calls/month. |
| OpenRouter `:free` ([limits](https://openrouter.ai/docs/api/reference/limits)) | Free. Buying ≥$10 of credits once raises the limit to 1,000 RPD, which breaks $0. | **20 RPM, 50 RPD** with under $10 of credits purchased | Model-dependent (UNVERIFIED) | Not checked | Provider logging per model: UNVERIFIED. Emergency fallback only. |
| Ollama (local) ([nomic-embed-text](https://ollama.com/library/nomic-embed-text)) | Free, self-hosted | `nomic-embed-text`: 274 MB, 2K context. Dims not on that page; **768** per the [fastembed table](https://qdrant.github.io/fastembed/examples/Supported_Models/). | Model-dependent | Yes | Local dev only. A public host for it is not $0 (no free host above has the RAM, except HF, which now needs PRO). |
| **fastembed in-process (CPU, ONNX)** ([models](https://qdrant.github.io/fastembed/examples/Supported_Models/)) | Free (open source) | `BAAI/bge-small-en-v1.5`: **384** dims, 0.067 GB. `all-MiniLM-L6-v2`: 384, 0.090 GB. `snowflake-arctic-embed-m`: 768, 0.43 GB. `nomic-embed-text-v1.5`: 768, 0.52 GB. | – | Yes | Data never leaves the app. 0.52 GB nomic plus dependencies would exceed Vercel's 500 MB Python bundle (needs the Large Functions beta). bge-small fits easily. |

| Score | Z | T | P | S | R | E | D | X |
|---|---|---|---|---|---|---|---|---|
| Groq Free | 5 | 4 | – | 4 | 2 | 5 | – | 4 |
| Gemini Free | 5 | 5 | – | 2 | 3 | 5 | – | 4 |
| HF Inference | 1 | 4 | – | 4 | 4 | 4 | – | 3 |
| Mistral | 1 | 4 | – | 4 | 4 | 4 | – | 3 |
| Cohere trial | 3 | 4 | – | 3 | 1 | 4 | – | 2 |
| OpenRouter :free | 4 | 3 | – | 2 | 2 | 5 | – | 2 |
| Ollama (local) | 5 | 4 | – | 5 | 1 | 3 | – | 1 |
| fastembed in-process | 5 | 5 | – | 5 | 5 | 4 | – | 4 |

---

## 6. Recommendation

### PRIMARY: three accounts, zero cards, one domain

> **Adopted with changes (2026-12-21, see ADR.md):** the repo layout is Next.js at root plus `api/` (not `frontend/` and `backend/`). Files go in Postgres with a 4 MB cap instead of Vercel Blob (ADR-0008), and ingestion runs in the request instead of Vercel Queues. Everything else (Vercel Services, Neon, Groq, fastembed 384-d) is adopted as recommended.


| Layer | Choice | Why |
|---|---|---|
| Frontend + backend | **One Vercel Hobby project with Vercel Services (Beta)**. `frontend/` holds Next.js. `backend/` holds FastAPI (`main:app`). `vercel.json` rewrites `/api/(.*)` to FastAPI and everything else to Next.js. | One public origin, so cookies are first-party and same-site with no proxy hop. SSE runs through `StreamingResponse`. No card. |
| Background ingestion | **Vercel Queues** (Hobby: first 1M ops) pushes to a FastAPI consumer. Each job stays under 300 s. Fallback: ingest synchronously inside an SSE response that streams progress events. | 300 s is ample for one ≤10 MB PDF with in-process embeddings. Progress events also serve the agent-transparency goal. |
| Uploads | **Vercel Blob client upload**: the browser sends files straight to Blob, and FastAPI reads them by URL. | Bypasses the 4.5 MB function body cap. Same Vercel account. |
| DB | **Neon Free**: Postgres + pgvector, `vector(384)` with an HNSW cosine index. | No card. Auto-resumes in about a few hundred ms. No 7-day pause. |
| LLM | **Groq Free**: `openai/gpt-oss-120b` for tool calls and strict `json_schema`. Rotate to `gpt-oss-20b` and `qwen/qwen3.8-27b` on 429; each model has its own quota. | Free, no card, and fast, which suits a live demo. |
| Embeddings | **fastembed `BAAI/bge-small-en-v1.5`, in-process** in FastAPI. Bundle the model files at build time; FS is read-only except `/tmp`. | No extra provider and no rate limit. Data stays in-app. 67 MB fits the 500 MB bundle. Local dev and prod are identical. |

### FALLBACK: used if Services beta breaks or the Hobby compute allowance is at risk

| Layer | Choice | Notes |
|---|---|---|
| Frontend | Vercel Hobby (Next.js only). `next.config` `rewrites()` sends `/api/:path*` to `https://<app>.onrender.com/api/:path*`. | Keeps one public origin and same-site cookies. External-rewrite timeout is **120 s**, so keep each SSE turn under 120 s. |
| Backend | **Render Free**: FastAPI Docker with fastembed in-process. Ingestion runs as FastAPI `BackgroundTasks`. | 512 MB RAM (whether fastembed + LangGraph fit is UNVERIFIED; measure it). 15-min spin-down and about 1-min cold start. A card may be requested (UNVERIFIED). |
| DB + files | **Neon Free**, with files in `bytea`. Upload goes directly to Render through the browser's `/api` path. | Two hosting providers plus Groq. If the Render card prompt blocks signup, no no-card Python host remains (see blockers). |

### Embedding standard

**`BAAI/bge-small-en-v1.5`, 384 dimensions, cosine, `vector(384)` + HNSW.**

Rejected alternatives:

- **Gemini embeddings (768/3072).** Free-tier inputs are used for training, and the free tier is prohibited for users in the EEA, Switzerland and the UK. The default 3072 dims also exceed the 2,000-dim HNSW cap.
- **`nomic-embed-text` (768).** Its 0.52 GB weights exceed the 500 MB Vercel Python bundle.

Upgrade path: `snowflake-arctic-embed-m` (768 dims, 0.43 GB). This needs a re-embed and a column migration.

### Free-tier risks to document

1. **LLM quota is the bottleneck.** On the Groq table shown, each model allows 100 RPD and 8K TPM. One agent turn takes about 2–3 LLM calls, so the app handles roughly 100–150 turns/day across 3 models, and only about 2 RAG calls/min per model at 8K TPM. **500 requests/day is not reachable on verified free LLM limits.** Mitigations:
   - per-visitor turn quota;
   - compact prompts and top-k;
   - replay of recorded agent traces when the quota is exhausted;
   - a clear "demo quota reached" state.
2. **Groq limits are ambiguous**: the page calls the table "base limits for the Developer plan" (UNVERIFIED). Check the console limits page after signup.
3. **Vercel Hobby is "personal or non-commercial use" only.** A non-revenue personal portfolio fits, but "commercial" is undefined in the ToS. Add no ads, payments or client work.
4. **Going over any Vercel allowance pauses the whole team, and the site goes down until action is taken.** The binding caps are 4 Active-CPU-hrs and 360 GB-hrs memory (2 GB fixed, so about 180 instance-hours). Keep each SSE turn short and watch the Usage page.
5. **Vercel Services is Beta.** Behaviour may change. The fallback architecture is ready.
6. **300 s function cap** applies to ingestion and long agent runs. **The 4.5 MB request body cap** forces the Blob client upload.
7. **Neon**: 5-min scale-to-zero adds a few hundred ms to the first query. Over 100 CU-hrs or 5 GB egress, the DB is suspended until next month.
8. **Cold starts**: importing the Python runtime, LangGraph and the ONNX model on a new instance costs seconds and Active CPU. Render (fallback) adds about 1 min after 15 min idle.
9. **No backups on free tiers.** Keep seed data and migrations in git so the DB can be rebuilt with one command.
10. **Gemini free tier as a fallback LLM**: inputs are used for training, humans may review them, and it is not allowed for EEA/UK/CH users. Use it only with geo-gating (`x-vercel-ip-country`) or not at all.
11. **Cards**: R2, Koyeb, Fly.io and Cloud Run all need a card or billing account, and overage on those bills automatically. HF Docker Spaces now need PRO at $9/month.
12. **Uploaded documents** go to Groq as RAG context. Tell visitors not to upload real or personal data.
