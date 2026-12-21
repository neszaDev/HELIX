# HELIX AI
## Enterprise Knowledge & Operations Agent

**Project Type:** AI SaaS / Applied AI Engineering  
**Development Duration:** 14 calendar days (10 working days)  
**Architecture:** Modular Monolith  
**Primary Focus:** RAG Engineering + AI Agent Engineering  
**Status:** Development Specification v1.0

---

# 1. Product Requirements Document (PRD)

## 1.1 Product Vision

Helix AI is an enterprise AI assistant that allows employees to search internal knowledge, understand company documents, and execute approved business operations through AI-powered tools.

The product combines Retrieval-Augmented Generation (RAG) with an agent orchestration layer.

The AI must not only answer questions but also interact with authorized business systems.

## 1.2 Problem Statement

Companies have information distributed across:
- PDF documents
- DOCX files
- Internal knowledge bases
- Product catalogs
- Order management systems
- Operational databases

Employees spend time searching for information and performing repetitive operations.

Traditional chatbots cannot reliably retrieve company-specific knowledge or execute business workflows.

Helix AI solves this by combining grounded answers and controlled tool execution.

## 1.3 Target Users

**Admin**
- Upload and manage documents
- Manage knowledge sources
- View evaluation results
- Monitor AI usage

**Employee**
- Ask questions about internal knowledge
- Receive answers with citations
- Request business operations
- Review agent execution history

## 1.4 Core Features

### F01 — Authentication and Access Control
- User login
- Organization isolation
- Admin and employee roles
- Document access permissions

### F02 — Document Ingestion
- PDF and TXT upload
- Text extraction
- Text normalization
- Chunking
- Embedding generation
- Vector storage
- Ingestion status tracking
- Failed ingestion handling

### F03 — RAG Question Answering
- Natural language questions
- Semantic retrieval
- Metadata filtering
- Similarity ranking
- Context construction
- Grounded generation
- Source citations

### F04 — AI Agent
The Agent can:
- Search internal knowledge
- Look up product information
- Look up order status
- Create support tickets
- Request human approval for sensitive actions

### F05 — Agent Execution History
Record:
- User query
- Agent steps
- Tool calls
- Tool results
- Execution status
- Token usage
- Execution duration

### F06 — Evaluation
- Retrieval quality
- Answer relevance
- Faithfulness
- Citation correctness
- Tool selection accuracy
- Tool execution success

### F07 — Observability
- Request logging
- LLM latency
- Token usage
- Error tracking
- Agent traces

## 1.5 MVP Scope

### Must Have

1. Authentication
2. Document upload
3. Document ingestion pipeline
4. Vector search
5. RAG chat with citations
6. Agent with at least three tools
7. Agent execution trace
8. Basic evaluation dataset
9. Docker deployment

### Should Have

1. Hybrid search
2. Reranking
3. Human approval workflow
4. Cost tracking
5. Basic admin dashboard

### Out of Scope

To protect the two-week timeline:

- Multi-agent architecture
- Fine-tuning foundation models
- Voice interaction
- Real external ERP integrations
- Complex billing
- Multi-region deployment
- Kubernetes
- Autonomous financial transactions

The MVP uses simulated business data for orders and products. Its architecture should allow real integrations later.

## 1.6 Acceptance Criteria

| Feature | Acceptance criteria |
|---|---|
| Upload | Accept valid PDF/TXT |
| Ingestion | Documents become searchable |
| RAG | Answers based on retrieved context |
| Citations | Show source document and page where available |
| Agent | Select appropriate tools |
| Tool security | Reject unauthorized actions |
| History | Save execution steps |
| Evaluation | Run repeatable test cases |
| Deployment | Start with Docker Compose |

---

# 2. System Architecture

## 2.1 Architecture Style

Use a **Modular Monolith**.

Why:
- Easier to build within two weeks
- Easier local development
- Lower operational complexity
- Clear module boundaries
- Can extract services later if required

## 2.2 High-Level Architecture

```text
                  USER
                    |
                    v
              NEXT.JS APP
                    |
                    v
               FASTAPI
                    |
          AUTH / ORGANIZATION
                    |
          AGENT ORCHESTRATOR
                    |
          +---------+---------+
          |                   |
          v                   v
      RAG ENGINE          TOOL REGISTRY
          |                   |
     RETRIEVER           +-----+------+
          |              |     |      |
     RERANKER         Search  Order  Ticket
          |           Tool   Tool   Tool
     CONTEXT BUILDER
          |
          v
          LLM
          |
          v
    GROUNDED RESPONSE
          |
          v
       NEXT.JS UI


        DATA LAYER
  +------------------------+
  | PostgreSQL             |
  | - Users                |
  | - Organizations        |
  | - Documents            |
  | - Chunks               |
  | - Embeddings           |
  | - Conversations        |
  | - Agent Runs            |
  | - Tool Calls           |
  +------------------------+
```

## 2.3 Document Ingestion Pipeline

```text
PDF / TXT Upload
       |
       v
File Validation
       |
       v
Text Extraction
       |
       v
Text Normalization
       |
       v
Chunking
       |
       v
Embedding Generation
       |
       v
PostgreSQL + pgvector
       |
       v
Document READY
```

Requirements:

- Use stable document IDs.
- Preserve source filename.
- Preserve page numbers when available.
- Store chunk index.
- Store chunk metadata.
- Prevent duplicate ingestion where practical.
- Mark failures and allow retry.
- Avoid embedding empty chunks.

## 2.4 RAG Query Pipeline

```text
User Question
      |
      v
Query Validation
      |
      v
Query Embedding
      |
      v
Vector Retrieval
      |
      v
Metadata / Permission Filter
      |
      v
Reranking (optional MVP enhancement)
      |
      v
Top-K Context
      |
      v
LLM Generation
      |
      v
Citation Validation
      |
      v
Answer + Sources
```

Initial retrieval defaults:

- Top K: 5
- Chunk size: approximately 700 tokens
- Chunk overlap: approximately 100 tokens
- Similarity threshold: configurable
- Embedding model: configurable
- Reranking: optional after baseline evaluation

These are starting values, not universal optimal settings. Measure retrieval quality against your own dataset.

## 2.5 Agent Architecture

Use LangGraph for stateful orchestration.

```text
                  USER MESSAGE
                        |
                        v
                   AGENT NODE
                        |
                  DECISION NODE
                        |
             +----------+----------+
             |          |          |
             v          v          v
          RAG TOOL   ORDER TOOL  TICKET TOOL
             |          |          |
             +----------+----------+
                        |
                        v
                  RESULT CHECK
                        |
                  +-----+-----+
                  |           |
                  v           v
                REPLY      APPROVAL
                              |
                              v
                       HUMAN DECISION
                              |
                              v
                         EXECUTION
```

Important engineering rules:

1. Agent must have a limited tool allowlist.
2. Tools must validate their own inputs.
3. Organization and user permissions must be checked in the backend, not trusted from LLM output.
4. The Agent cannot directly execute arbitrary SQL.
5. External side effects must use explicit authorization.
6. Tool calls must have timeouts and error handling.
7. Agent execution must have a maximum step limit.
8. Every tool execution must be auditable.

For MVP, order lookup and knowledge search are read-only. Ticket creation is the only write operation and must be idempotent.

---

# 3. Database Design

Database: PostgreSQL 17 + pgvector.

Use UUID primary keys and UTC timestamps.

## 3.1 Entity Relationships

```text
organizations
      |
      +---- users
      |
      +---- documents
      |        |
      |        +---- document_chunks
      |
      +---- conversations
      |        |
      |        +---- messages
      |        |
      |        +---- agent_runs
      |                  |
      |                  +---- tool_calls
      |
      +---- support_tickets
```

## 3.2 Schema

### organizations

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| name | VARCHAR(150) | NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL |

### users

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK |
| email | VARCHAR(255) | UNIQUE |
| password_hash | TEXT | NOT NULL |
| role | VARCHAR(30) | NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL |

Roles: ADMIN, EMPLOYEE.

### documents

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK |
| filename | TEXT | NOT NULL |
| mime_type | VARCHAR(100) | NOT NULL |
| storage_path | TEXT | NOT NULL |
| checksum | VARCHAR(64) | |
| status | VARCHAR(30) | NOT NULL |
| error_message | TEXT | |
| created_by | UUID | FK users |
| created_at | TIMESTAMPTZ | NOT NULL |

Document statuses:

PENDING, PROCESSING, READY, FAILED.

### document_chunks

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| document_id | UUID | FK |
| organization_id | UUID | FK |
| chunk_index | INTEGER | NOT NULL |
| content | TEXT | NOT NULL |
| embedding | VECTOR(1536) | |
| page_number | INTEGER | |
| metadata | JSONB | |
| created_at | TIMESTAMPTZ | NOT NULL |

The vector dimension must match the selected embedding model. Change it if a different model is selected.

### conversations

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK |
| user_id | UUID | FK |
| title | TEXT | |
| created_at | TIMESTAMPTZ | NOT NULL |
| updated_at | TIMESTAMPTZ | NOT NULL |

### messages

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| conversation_id | UUID | FK |
| role | VARCHAR(20) | NOT NULL |
| content | TEXT | NOT NULL |
| citations | JSONB | |
| created_at | TIMESTAMPTZ | NOT NULL |

### agent_runs

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| conversation_id | UUID | FK |
| organization_id | UUID | FK |
| status | VARCHAR(30) | NOT NULL |
| input_tokens | INTEGER | DEFAULT 0 |
| output_tokens | INTEGER | DEFAULT 0 |
| latency_ms | INTEGER | |
| error_message | TEXT | |
| started_at | TIMESTAMPTZ | |
| completed_at | TIMESTAMPTZ | |

### tool_calls

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| agent_run_id | UUID | FK |
| tool_name | VARCHAR(100) | NOT NULL |
| arguments | JSONB | |
| result | JSONB | |
| status | VARCHAR(30) | NOT NULL |
| requires_approval | BOOLEAN | DEFAULT FALSE |
| created_at | TIMESTAMPTZ | NOT NULL |

### support_tickets

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| organization_id | UUID | FK |
| created_by | UUID | FK users |
| title | VARCHAR(255) | NOT NULL |
| description | TEXT | NOT NULL |
| priority | VARCHAR(20) | NOT NULL |
| status | VARCHAR(20) | NOT NULL |
| idempotency_key | VARCHAR(100) | |
| created_at | TIMESTAMPTZ | NOT NULL |

## 3.3 Required Indexes

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE INDEX idx_documents_org
ON documents(organization_id);

CREATE INDEX idx_chunks_document
ON document_chunks(document_id);

CREATE INDEX idx_chunks_org
ON document_chunks(organization_id);

CREATE INDEX idx_chunks_embedding
ON document_chunks
USING hnsw (embedding vector_cosine_ops);

CREATE INDEX idx_conversations_user
ON conversations(user_id, updated_at DESC);

CREATE INDEX idx_messages_conversation
ON messages(conversation_id, created_at);

CREATE INDEX idx_agent_runs_conversation
ON agent_runs(conversation_id, started_at DESC);

CREATE UNIQUE INDEX idx_ticket_idempotency
ON support_tickets(organization_id, idempotency_key)
WHERE idempotency_key IS NOT NULL;
```

Ensure all queries filter by organization_id and enforce document-level access where applicable.

---

# 4. API Design

Base path: `/api/v1`

All endpoints require authentication unless explicitly stated.

## 4.1 Authentication

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /auth/register | Create account |
| POST | /auth/login | Login |
| POST | /auth/refresh | Refresh access token |
| POST | /auth/logout | Logout |

Use secure password hashing and HttpOnly cookies for browser sessions. Implement CSRF protection when using cookie-based authentication.

## 4.2 Documents

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /documents | Upload document |
| GET | /documents | List documents |
| GET | /documents/{id} | Get document |
| DELETE | /documents/{id} | Delete document |
| POST | /documents/{id}/retry | Retry ingestion |

Upload response:

```json
{
  "id": "uuid",
  "filename": "employee-handbook.pdf",
  "status": "PROCESSING"
}
```

## 4.3 Chat

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /conversations | Create conversation |
| GET | /conversations | List conversations |
| GET | /conversations/{id} | Conversation details |
| POST | /conversations/{id}/messages | Send message |
| GET | /conversations/{id}/messages | Message history |

Chat response should support Server-Sent Events (SSE).

Example event sequence:

```text
event: status
data: {"status":"retrieving"}

event: token
data: {"content":"According to"}

event: citation
data: {"document_id":"uuid","page":4}

event: done
data: {"message_id":"uuid"}
```

## 4.4 Agent

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /agent/run | Start agent execution |
| GET | /agent/runs/{id} | Get execution |
| GET | /agent/runs/{id}/trace | Get execution trace |
| POST | /agent/runs/{id}/approve | Approve action |
| POST | /agent/runs/{id}/reject | Reject action |

Example request:

```json
{
  "conversation_id": "uuid",
  "message": "Check order ORD-1001 and create a ticket if delayed"
}
```

Example response:

```json
{
  "run_id": "uuid",
  "status": "RUNNING"
}
```

## 4.5 Evaluation

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /evaluations/run | Execute evaluation |
| GET | /evaluations | List evaluation runs |
| GET | /evaluations/{id} | Evaluation details |

Evaluation runs should be restricted to administrators.

---

# 5. Folder Structure

Use a monorepo.

```text
helix-ai/
│
├── apps/
│   ├── web/
│   │   ├── app/
│   │   │   ├── login/
│   │   │   ├── dashboard/
│   │   │   ├── knowledge/
│   │   │   ├── chat/
│   │   │   ├── agent-runs/
│   │   │   └── settings/
│   │   ├── components/
│   │   │   ├── chat/
│   │   │   ├── documents/
│   │   │   ├── agent/
│   │   │   └── ui/
│   │   ├── lib/
│   │   └── package.json
│   │
│   └── api/
│       ├── app/
│       │   ├── main.py
│       │   ├── core/
│       │   │   ├── config.py
│       │   │   ├── security.py
│       │   │   └── dependencies.py
│       │   │
│       │   ├── modules/
│       │   │   ├── auth/
│       │   │   ├── organizations/
│       │   │   ├── documents/
│       │   │   ├── ingestion/
│       │   │   ├── rag/
│       │   │   ├── agent/
│       │   │   ├── tools/
│       │   │   ├── conversations/
│       │   │   └── evaluations/
│       │   │
│       │   ├── infrastructure/
│       │   │   ├── database/
│       │   │   ├── llm/
│       │   │   ├── embeddings/
│       │   │   └── storage/
│       │   │
│       │   └── shared/
│       │
│       ├── migrations/
│       ├── tests/
│       ├── pyproject.toml
│       └── Dockerfile
│
├── packages/
│   └── shared-types/
│
├── evals/
│   ├── datasets/
│   ├── retrieval/
│   └── agent/
│
├── docs/
│   ├── PRD.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   └── API.md
│
├── infra/
│   └── docker/
│
├── docker-compose.yml
├── .env.example
├── README.md
└── .gitignore
```

## Module Responsibilities

**documents**
- Document metadata
- Upload validation
- Access control

**ingestion**
- Text extraction
- Chunking
- Embedding
- Pipeline orchestration

**rag**
- Query embedding
- Retrieval
- Reranking
- Context building
- Citation generation

**agent**
- Agent state
- Workflow graph
- Orchestration
- Execution limits

**tools**
- Search knowledge
- Lookup order
- Search products
- Create ticket

**evaluations**
- Dataset loading
- Retrieval metrics
- Answer evaluation
- Agent tool evaluation

---

# 6. Development Tasks

The target is 10 working days across two calendar weeks.

## Week 1 — Build the AI Foundation

### Day 1: Project Bootstrap

- [ ] Create monorepo
- [ ] Setup Next.js
- [ ] Setup FastAPI
- [ ] Setup PostgreSQL + pgvector
- [ ] Setup Docker Compose
- [ ] Configure environment variables
- [ ] Add health check endpoint
- [ ] Configure linting and formatting

**Acceptance:** Web, API and database start successfully.

### Day 2: Database +