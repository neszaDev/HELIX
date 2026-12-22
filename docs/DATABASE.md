# HELIX AI — Database Design

PostgreSQL 17 + pgvector. Schema owned by SQLAlchemy 2 models in `api/app/`, migrated by Alembic (`api/migrations/`). UUID primary keys (`gen_random_uuid()`); all timestamps are `TIMESTAMPTZ` in UTC.

## 1. Entity relationships

```mermaid
erDiagram
  organizations ||--o{ users : has
  organizations ||--o{ documents : owns
  organizations ||--o{ products : sells
  organizations ||--o{ orders : records
  organizations ||--o{ support_tickets : tracks
  organizations ||--o{ evaluation_runs : runs
  users ||--o{ sessions : "signs in"
  users ||--o{ conversations : starts
  documents ||--o{ document_chunks : "split into"
  conversations ||--o{ messages : contains
  conversations ||--o{ agent_runs : triggers
  messages |o--o| agent_runs : "answered by"
  agent_runs ||--o{ tool_calls : executes
  agent_runs ||--o{ llm_calls : spends
  tool_calls |o--o| support_tickets : creates
  orders ||--o{ order_lines : has
  products ||--o{ order_lines : "ordered as"
  evaluation_runs ||--o{ evaluation_results : produces
```

## 2. Tables

Every tenant-owned table carries `organization_id`. The column is repeated on child tables (chunks, runs, tool calls) on purpose, so that every query filters on it directly without a join (see §4).

### organizations
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| name | VARCHAR(150) | NOT NULL |
| is_demo | BOOLEAN | NOT NULL DEFAULT false |
| last_doc_number | INTEGER | NOT NULL DEFAULT 0 (last `DOC-nn` handed out; never decreases, so codes are not reused after deletes) |
| last_run_number | INTEGER | NOT NULL DEFAULT 0 (last `RUN-nnnn` handed out; `UPDATE … RETURNING` serialises concurrent runs) |
| last_ticket_number | INTEGER | NOT NULL DEFAULT 0 (last `TCK-nnnn`, same pattern; migration 0006) |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

### users
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK → organizations ON DELETE CASCADE, NOT NULL |
| email | CITEXT | UNIQUE, NOT NULL |
| full_name | VARCHAR(120) | NOT NULL |
| password_hash | TEXT | NOT NULL (Argon2id) |
| role | VARCHAR(20) | NOT NULL, CHECK IN ('ADMIN','EMPLOYEE') |
| is_demo | BOOLEAN | NOT NULL DEFAULT false (demo users can't change password/email) |
| created_at | TIMESTAMPTZ | NOT NULL |

### sessions
Server-side sessions, used instead of JWT access/refresh tokens (ADR-0003). The cookie holds a random 256-bit token; only `HMAC-SHA256(SESSION_SECRET, token)` (hex) is stored, so a leaked table cannot be replayed without the secret.
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| user_id | UUID | FK → users ON DELETE CASCADE, NOT NULL |
| token_hash | CHAR(64) | UNIQUE, NOT NULL |
| csrf_token | CHAR(43) | NOT NULL |
| expires_at | TIMESTAMPTZ | NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL |
| last_seen_at | TIMESTAMPTZ | NOT NULL |

### documents
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| created_by | UUID | FK → users ON DELETE SET NULL |
| doc_number | INTEGER | NOT NULL, UNIQUE per org (shown as `DOC-nn`) |
| filename | TEXT | NOT NULL (original name, display only) |
| mime_type | VARCHAR(100) | NOT NULL, CHECK IN ('application/pdf','text/plain') |
| size_bytes | INTEGER | NOT NULL, CHECK > 0 |
| (file bytes) | — | stored in `document_files`, see below (ADR-0008) |
| checksum | CHAR(64) | NOT NULL (SHA-256) |
| status | VARCHAR(20) | NOT NULL, CHECK IN ('PENDING','PROCESSING','READY','FAILED') |
| page_count | INTEGER | |
| chunk_count | INTEGER | NOT NULL DEFAULT 0 |
| error_message | TEXT | user-safe message only |
| attempts | SMALLINT | NOT NULL DEFAULT 0 |
| is_seeded | BOOLEAN | NOT NULL DEFAULT false (demo can't delete) |
| created_at / updated_at | TIMESTAMPTZ | NOT NULL |

Unique: `(organization_id, checksum)` blocks duplicate uploads in an org.

### document_files
| Column | Type | Constraints |
|---|---|---|
| document_id | UUID | PK, FK → documents ON DELETE CASCADE |
| content | BYTEA | NOT NULL (≤ `MAX_UPLOAD_MB`) |

Kept apart from `documents` so that list queries never read file bytes. The storage interface (`api/app/infrastructure/storage.py`) has a Postgres backend only; an object-store backend is future work.

### document_chunks
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| document_id | UUID | FK → documents ON DELETE CASCADE, NOT NULL |
| organization_id | UUID | FK, NOT NULL |
| chunk_index | INTEGER | NOT NULL |
| page_number | INTEGER | NULL for TXT |
| content | TEXT | NOT NULL, CHECK length(trim(content)) > 0 |
| token_count | INTEGER | NOT NULL |
| embedding | VECTOR(`EMBEDDING_DIM`) | NOT NULL |
| embedding_model | VARCHAR(100) | NOT NULL |
| metadata | JSONB | NOT NULL DEFAULT '{}' (char offsets, heading) |
| created_at | TIMESTAMPTZ | NOT NULL |

Unique: `(document_id, chunk_index)`.

### conversations
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| user_id | UUID | FK → users ON DELETE CASCADE, NOT NULL |
| title | VARCHAR(200) | |
| session_id | UUID | FK → sessions ON DELETE SET NULL, indexed (migration 0005). Demo only: every visitor signs in as the same demo user, so a demo chat belongs to the visitor's session and is invisible to other visitors |
| created_at / updated_at | TIMESTAMPTZ | NOT NULL |

### messages
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| conversation_id | UUID | FK ON DELETE CASCADE, NOT NULL |
| organization_id | UUID | FK, NOT NULL |
| role | VARCHAR(20) | NOT NULL, CHECK IN ('user','assistant') |
| content | TEXT | NOT NULL |
| citations | JSONB | NOT NULL DEFAULT '[]': `[{chunk_id, document_id, page, code, score}]` |
| agent_run_id | UUID | FK → agent_runs ON DELETE SET NULL |
| created_at | TIMESTAMPTZ | NOT NULL |

### agent_runs
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| conversation_id | UUID | FK ON DELETE CASCADE, NOT NULL |
| user_id | UUID | FK → users, NOT NULL |
| run_number | INTEGER | NOT NULL; per-org sequence shown as `RUN-0192` |
| status | VARCHAR(30) | NOT NULL, CHECK IN ('RUNNING','AWAITING_APPROVAL','COMPLETED','FAILED','REJECTED','CANCELLED') |
| input | TEXT | NOT NULL (user request) |
| reasoning_summary | TEXT | model-written public summary, never hidden chain-of-thought |
| provider / model | VARCHAR(50) / VARCHAR(100) | |
| iterations | SMALLINT | NOT NULL DEFAULT 0 |
| input_tokens / output_tokens | INTEGER | NOT NULL DEFAULT 0 |
| latency_ms | INTEGER | |
| error_code / error_message | VARCHAR(50) / TEXT | |
| thread_id | VARCHAR(100) | NOT NULL, LangGraph checkpoint thread |
| resumed_at | TIMESTAMPTZ | NULL; set when an approval decision resumes the run. The stale-run reaper measures RUN_TIMEOUT_S from `coalesce(resumed_at, started_at)` (migration 0006) |
| is_showcase | BOOLEAN | NOT NULL DEFAULT false; a recorded real run that can be replayed when the quota runs out (ADR-0009) |
| started_at / completed_at | TIMESTAMPTZ | |

Unique: `(organization_id, run_number)`.

### tool_calls
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| agent_run_id | UUID | FK ON DELETE CASCADE, NOT NULL |
| step | SMALLINT | NOT NULL (shown as `#4`) |
| tool_name | VARCHAR(50) | NOT NULL, CHECK IN the allowlist |
| arguments | JSONB | NOT NULL (validated) |
| result | JSONB | truncated to 8 KB |
| status | VARCHAR(30) | NOT NULL, CHECK IN ('PENDING','AWAITING_APPROVAL','APPROVED','REJECTED','SUCCEEDED','FAILED','TIMED_OUT') |
| requires_approval | BOOLEAN | NOT NULL DEFAULT false |
| decided_by | UUID | FK → users |
| decided_at | TIMESTAMPTZ | |
| decision_note | VARCHAR(500) | |
| idempotency_key | VARCHAR(100) | |
| error_message | TEXT | |
| latency_ms | INTEGER | |
| created_at | TIMESTAMPTZ | NOT NULL |

Unique: `(agent_run_id, step)`.

### llm_calls (observability)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| agent_run_id | UUID | FK ON DELETE CASCADE, NULL |
| request_id | VARCHAR(40) | NOT NULL |
| purpose | VARCHAR(20) | CHECK IN ('chat','agent','embed_query','embed_doc','eval_judge') |
| provider / model | VARCHAR(50) / VARCHAR(100) | NOT NULL |
| input_tokens / output_tokens | INTEGER | NOT NULL DEFAULT 0 |
| latency_ms | INTEGER | NOT NULL |
| status | VARCHAR(20) | CHECK IN ('OK','ERROR','QUOTA','TIMEOUT') |
| error_code | VARCHAR(50) | |
| created_at | TIMESTAMPTZ | NOT NULL |

### products / orders / order_lines (simulated business data)
| products | type |
|---|---|
| id UUID PK, organization_id FK, sku VARCHAR(30), name VARCHAR(200), category VARCHAR(60), unit VARCHAR(20) (bag, m², length, box), price_cents INTEGER, stock_qty INTEGER, spec JSONB | UNIQUE(organization_id, sku) |

| orders | type |
|---|---|
| id UUID PK, organization_id FK, order_number VARCHAR(20) (`ORD-1042`), customer_name VARCHAR(120), status VARCHAR(20) CHECK IN ('PLACED','PICKING','DISPATCHED','PARTIALLY_DELIVERED','DELIVERED','DELAYED','CANCELLED'), delivery_site VARCHAR(200), promised_date DATE, delivered_at TIMESTAMPTZ, notes TEXT, created_at | UNIQUE(organization_id, order_number) |

| order_lines | type |
|---|---|
| id UUID PK, order_id FK CASCADE, product_id FK, qty_ordered INTEGER, qty_delivered INTEGER | CHECK qty_delivered ≤ qty_ordered |

### llm_breakers (circuit breaker, migration 0004)
| Column | Type | Constraints |
|---|---|---|
| provider | VARCHAR(50) | PK |
| model | VARCHAR(100) | PK |
| open_until | TIMESTAMPTZ | NOT NULL. The model is skipped until then: `Retry-After` seconds, else the next UTC midnight |
| reason | VARCHAR(50) | NOT NULL (`rate_limited`) |

Shared by every instance, because serverless instances share no memory. A 429 upserts the row; nothing deletes it (an expired row is simply ignored).

### usage_counters (rate limits and quotas)
| Column | Type | Constraints |
|---|---|---|
| scope | VARCHAR(80) | e.g. `user:<id>:chat:min`, `global:groq:day`, `ip:<hash>:login` |
| window_start | TIMESTAMPTZ | |
| count | INTEGER | NOT NULL DEFAULT 0 |
| | | PK (scope, window_start) |

Incremented with `INSERT … ON CONFLICT DO UPDATE SET count = count + 1 RETURNING count`, which is atomic across serverless instances. Rows older than 2 days are purged by maintenance.

### support_tickets
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK, NOT NULL |
| ticket_number | INTEGER | NOT NULL (shown `TCK-0031`), UNIQUE(organization_id, ticket_number) |
| created_by | UUID | FK → users |
| approved_by | UUID | FK → users |
| order_id | UUID | FK → orders, NULL |
| tool_call_id | UUID | FK → tool_calls, NULL |
| title | VARCHAR(200) | NOT NULL |
| description | TEXT | NOT NULL |
| category | VARCHAR(30) | CHECK IN ('DAMAGED','DELAYED','WRONG_ITEM','RETURN','BILLING','OTHER') |
| priority | VARCHAR(10) | CHECK IN ('LOW','MEDIUM','HIGH','URGENT') |
| status | VARCHAR(20) | CHECK IN ('OPEN','IN_PROGRESS','RESOLVED','CLOSED') |
| idempotency_key | VARCHAR(100) | |
| created_at | TIMESTAMPTZ | NOT NULL |

### evaluation_runs / evaluation_results
| evaluation_runs | |
|---|---|
| id UUID PK, organization_id FK, started_by FK users, dataset_name VARCHAR(80), dataset_version VARCHAR(20), config JSONB (chunk size, overlap, k, threshold, models), status CHECK IN ('RUNNING','COMPLETED','FAILED'), summary JSONB (metric → mean), is_baseline BOOLEAN, started_at, completed_at | partial UNIQUE (organization_id, dataset_name) WHERE is_baseline |

| evaluation_results | |
|---|---|
| id UUID PK, evaluation_run_id FK CASCADE, case_id VARCHAR(60), category VARCHAR(30) ('retrieval','answer','agent','negative'), metrics JSONB (name → score 0..1), passed BOOLEAN, details JSONB (retrieved ids, expected ids, answer, tool chosen, judge rationale), latency_ms INTEGER | UNIQUE(evaluation_run_id, case_id) |

### LangGraph checkpoint tables
Created by `langgraph-checkpoint-postgres` (`PostgresSaver.setup()`), run from Alembic migration `0006_approvals` on its own autocommit connection, so all DDL goes through one path. `migrations/env.py` excludes the `checkpoint*` tables from autogenerate. Rows are keyed by `thread_id = agent_runs.thread_id`. They are pruned when a run reaches a terminal status (§6).

## 3. Indexes

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;

CREATE INDEX ix_documents_org_status   ON documents (organization_id, status);
CREATE INDEX ix_chunks_org_doc          ON document_chunks (organization_id, document_id);
CREATE INDEX ix_chunks_embedding_hnsw   ON document_chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
CREATE INDEX ix_conversations_user      ON conversations (organization_id, user_id, updated_at DESC);
CREATE INDEX ix_messages_conversation   ON messages (conversation_id, created_at);
CREATE INDEX ix_agent_runs_org_started  ON agent_runs (organization_id, started_at DESC);
CREATE INDEX ix_agent_runs_awaiting     ON agent_runs (organization_id) WHERE status = 'AWAITING_APPROVAL';
CREATE INDEX ix_tool_calls_run          ON tool_calls (agent_run_id, step);
CREATE INDEX ix_llm_calls_org_created   ON llm_calls (organization_id, created_at DESC);
CREATE INDEX ix_sessions_expires        ON sessions (expires_at);
CREATE UNIQUE INDEX ux_ticket_idem      ON support_tickets (organization_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
```

## 4. Vector configuration and tenant-safe retrieval

- Dimension: `EMBEDDING_DIM`, fixed by the chosen embedding model (default and rationale in TECHNICAL_REQUIREMENTS.md §AI). The migration reads it from settings at creation time. To change the model, run a new migration that alters the column, then re-embed (`scripts/reembed`). `embedding_model` on each row lets a mismatch be detected and refused at query time.
- Distance: cosine (`<=>`). Score shown to users = `1 - distance`.
- HNSW with org filtering: pgvector ≥ 0.8 supports iterative index scans, so `SET hnsw.iterative_scan = relaxed_order` stops the `WHERE organization_id = :org` filter from starving results on small tenants. At demo scale (< 50k chunks) an exact scan is also fast; the index is kept for realism.

Retrieval query (the only place vectors are read):

```sql
SELECT c.id, c.document_id, c.page_number, c.content, d.filename,
       1 - (c.embedding <=> :q) AS score
FROM document_chunks c
JOIN documents d ON d.id = c.document_id AND d.status = 'READY'
WHERE c.organization_id = :org_id
ORDER BY c.embedding <=> :q
LIMIT :k;
```

## 5. Organisation isolation

1. `organization_id` always comes from the server session, never from the request body or the LLM.
2. Repository functions take `org_id` as a required first argument; there is no unscoped query helper.
3. Lookups by ID use `WHERE id = :id AND organization_id = :org`. A miss returns 404, so nothing leaks about whether the row exists.
4. Tools receive an execution context `(org_id, user_id, role)` injected by the backend. Tool argument schemas contain no org or user fields.
5. Tests: a cross-org suite seeds two orgs and asserts 404 / empty results on every endpoint and tool (PRD AC1).

Row-Level Security is **not** used in the MVP (ADR-0004): the app connects with one role through a pooler, and RLS with `SET LOCAL` under transaction pooling adds risk with little benefit at this size. Listed as a future hardening step.

## 6. Data lifecycle

| Data | Lifecycle |
|---|---|
| Documents | Delete → chunks and `document_files` cascade in one transaction |
| Sessions | Expire after 7 days (sliding 24 h idle); expired and idle rows are purged whenever a session is created, and a sign-in replaces the browser's previous session |
| Checkpoints | Deleted when a run reaches COMPLETED / FAILED / REJECTED; AWAITING_APPROVAL runs older than 7 days → CANCELLED |
| Agent runs, tool calls, LLM calls | Kept (audit). Demo org: reset nightly by `scripts/reset_demo` (GitHub Actions cron) |
| Demo org | Seeded rows flagged `is_seeded`; reset restores the seed |

## 7. Migration strategy

- Alembic, one linear history, autogenerate then hand-review. Every migration has a `downgrade()`.
- `0001_initial`: extensions + all tables + indexes. `0002_langgraph_checkpoints`: checkpointer setup.
- Container start runs `alembic upgrade head` before the server. In production, migrations run as a release step in CI, against the database, before the new backend goes live.
- Seed data (`scripts/seed`) is idempotent and separate from migrations.
- Backups: Neon Free has limited point-in-time recovery, so a nightly `pg_dump` runs from GitHub Actions to an encrypted workflow artifact (retention ≤ 7 days). See DEPLOYMENT.md.
