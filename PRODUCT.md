# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

User-specified (HelixAI.md and the master execution prompt):

- Frontend: Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, Recharts
- Backend: Python, FastAPI, Pydantic, SQLAlchemy, Alembic
- AI: LangGraph for agent orchestration, LangChain only where useful, provider abstraction for LLMs and embeddings
- Data: PostgreSQL + pgvector
- Infra: Docker Compose (local), GitHub Actions; hosting free tier only, $0/month
- Tests: Pytest, Vitest, Playwright

Exact versions and any deviation are decided in docs/TECHNICAL_REQUIREMENTS.md, backed by an ADR.

## Users

Two audiences, in priority order.

1. **Evaluators of the portfolio** — technical recruiters, AI-engineering hiring managers and software engineers. They open the public demo with no setup and decide in minutes whether the author can build production-minded AI systems, not just call an LLM API.
2. **In-product user (the role the demo plays)** — a **customer-support agent** at a fictional construction-materials retailer. Their job: answer customer questions from company policy documents, look up products and order status, and raise support tickets. Ticket creation needs explicit approval. Roles inside the product: **Admin** (manages documents, runs evaluations, watches usage) and **Employee** (support agent: asks, looks up, requests actions).

## Product Purpose

HELIX AI is an enterprise knowledge and operations agent. It answers questions grounded in the company's own documents, with verifiable citations, and carries out a small set of authorized business operations through tools, with a human approving every write.

Success for the portfolio: an evaluator sees, within the first minute, that the agent's work is transparent and controlled. Success for the in-product user: correct, cited answers and safe, auditable actions with fewer manual lookups.

## Positioning

**Lead proof: agent transparency.** Every agent run is inspectable: each tool call with its arguments, result, latency, tokens and status, plus a visible approval gate before any write. Most demo chatbots hide this. HELIX makes the execution trace the product's centrepiece, backed by grounded citations and measured evaluation numbers.

## Operating Context

- **Demo company (fictional):** a retailer in wholesale and retail trade (ISIC/TSIC section G), specialising in retail sales of other construction materials: cement, aggregates, tiles, roofing, pipes and fittings, fasteners, sealants, tools.
- **Knowledge base:** seeded policy PDF/TXT documents, such as returns and damaged-goods policy, delivery and site-drop rules, bulk/trade pricing terms, product spec sheets, warranty terms and safety data notes.
- **Simulated systems:** product catalog (SKUs, units like bags/m²/lengths, stock), orders (delivery status, partial deliveries, delays), and support tickets.
- **Typical support requests:** "Was order ORD-1042 delivered in full?", "Can a customer return opened tile boxes?", "Which sealant suits exterior roofing?", "Pallet arrived damaged — open a ticket."
- **Evaluator flow:** open public URL, sign in to the safe demo account, try the chat and agent, inspect runs and eval results, read the README.

## Capabilities and Constraints

- Confirmed MVP capabilities: auth with organisation isolation and Admin/Employee roles; PDF/TXT upload and ingestion; vector retrieval; streamed RAG chat with citations; LangGraph agent with knowledge search, product lookup, order status and ticket creation; human approval for writes; persisted agent traces; reproducible evaluation; observability of tokens, latency and errors.
- Hard constraints: $0/month infrastructure; no paid APIs, no credits or trials as a foundation, no silent paid fallback; modular monolith; 14-day build; `docker compose up --build` runs the whole MVP locally.
- Safety constraints: the LLM never runs SQL; tools are allowlisted, validated and permission-checked server-side; ticket creation is idempotent; demo mode cannot perform unauthorised writes; no secrets in the repo.
- Out of scope: multi-agent, fine-tuning, voice, real ERP integrations, billing, multi-region, Kubernetes, autonomous financial transactions.
- **Undecided:** custom domain name (DNS provider is Cloudflare); the fictional company's name (chosen at seed time and must not match a real business); hosting providers (decided after docs/FREE_TIER_RESEARCH.md).

## Brand Commitments

- Product name: **HELIX AI**. No logo or visual identity exists yet.
- Must read as a real enterprise AI SaaS product, not a generic AI dashboard.
- Must never be described as production-proven. Implemented capabilities are kept separate from future plans.

## Evidence on Hand

- `HelixAI.md` — the author's development specification v1.0 (PRD, schema, API, folder layout, day plan).
- No real customers, testimonials, benchmarks or eval results exist. Evaluation numbers may only come from actual runs.
- All business data is simulated. No real brands, people or companies appear in seed data.

## Product Principles

1. **Show the work.** Every answer and action can be traced to its sources, tool calls and approvals.
2. **Grounded or silent.** No uncited claims from the knowledge base. Say plainly when the documents don't cover a question.
3. **Humans own writes.** The agent proposes and a person approves. Reads are fast, writes are deliberate.
4. **Measured, not claimed.** Quality statements come from reproducible evaluation runs.
5. **Free to run, honest about limits.** Zero-cost infrastructure, with every free-tier limitation documented rather than hidden.

## Accessibility & Inclusion

WCAG 2.2 AA as the baseline: keyboard-operable chat, trace inspector and approval dialog; streamed content announced politely to screen readers; status never conveyed by colour alone.
