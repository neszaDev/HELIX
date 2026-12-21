# M2 Documents and Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an admin uploads a PDF or TXT and gets back a READY document with page-aware, embedded chunks; failures are clear, retryable and tenant-scoped; the demo org ships with authored policy documents.

**Architecture:** `documents` module (router → service → Postgres) stores bytes in `document_files` and calls `ingestion.pipeline.ingest` inside the request (ADR-0008). The pipeline runs extract → normalise → chunk → embed → store. fastembed `BAAI/bge-small-en-v1.5` runs in-process from files bundled in `api/models/`; token windows use the model's own tokenizer.

**Tech Stack:** FastAPI 0.168 (`UploadFile`, python-multipart 0.0.37), pypdf 7.4.2, fastembed 0.10.0 (onnxruntime 1.32, tokenizers 0.23), SQLAlchemy 2.1 + pgvector, Alembic.

**Spec:** `docs/IMPLEMENTATION_PLAN.md` §M2; `docs/API.md` §Documents; `docs/DATABASE.md` §documents/document_files/document_chunks; `docs/TECHNICAL_REQUIREMENTS.md` §9–12; ADR-0007, ADR-0008; PRD AC2, F10.

## Global Constraints

- Uploads PDF/TXT only, ≤ `MAX_UPLOAD_MB=4` MB (413 `file_too_large`), ≤ `MAX_PDF_PAGES=200` pages; files stored in Postgres (`document_files`).
- Error codes: 400 `unsupported_file`, `empty_document`; 409 `duplicate_document`; 413 `file_too_large`; 403 `demo_restricted`; 404 `not_found` for any foreign-org ID.
- Status machine: PENDING → PROCESSING → READY | FAILED. PROCESSING/PENDING older than 10 min is reaped to FAILED. Retry only from FAILED.
- Chunking: `CHUNK_TOKENS=700`, `CHUNK_OVERLAP=100`, split on paragraph then sentence, one page per chunk, token counts from the embedding model's tokenizer, never an empty chunk.
- Embeddings: `BAAI/bge-small-en-v1.5`, 384 dims, normalised; query prefix `Represent this sentence for searching relevant passages: ` (model card); loaded once per process from `MODELS_DIR`, never downloaded at request time.
- Never log document text or file bytes. `error_message` is user-safe text only.
- Upload, retry, delete: **admin** only. Demo org seeded documents (`is_seeded`) cannot be deleted → 403 `demo_restricted`.
- Human code `DOC-<nn>` (zero-padded to 2) is derived from a per-org `doc_number`; never accepted as an identifier.
- Demo documents are fictional, for "Bricklore Supply Co. (demo)", and say so ("Synthetic demo document").

## Review Focus

1. **Hostile filename** (`../../etc/passwd.pdf`, CRLF, quotes, non-ASCII). Expect a sanitised display name and a safe `Content-Disposition`. Test: `test_download_filename_header_is_safe` (Task 2).
2. **Same file uploaded twice at once.** Expect one document and one 409, never a 500. Test: `test_concurrent_duplicate_upload_one_wins` (Task 2).
3. **TXT in Windows-1252, or with a UTF-8 BOM.** Expect readable text, not mojibake or a failure. Test: `test_extract_txt_cp1252_and_bom` (Task 1).
4. **Embedding fails mid-ingestion.** Expect FAILED with a user-safe message, zero chunks left behind, and no document text in logs. Test: `test_ingest_failure_leaves_no_chunks` (Task 2).
5. **One "sentence" longer than the window** (tables, run-on lists). Expect a hard split where every chunk ≤ size. Test: `test_chunk_splits_overlong_sentence` (Task 1).

---

### Task 1: Ingestion core: extract, normalise, chunk, embed

**Files:**
- Create: `api/app/modules/ingestion/{__init__,extract,normalize,chunk}.py`, `api/app/infrastructure/embeddings.py`, `scripts/fetch_models.py`
- Modify: `api/app/core/config.py` (`models_dir`), `api/pyproject.toml` (fastembed, pypdf, python-multipart), `.github/workflows/ci.yml` (fetch models, cached)
- Test: `api/tests/test_ingestion_core.py`, `api/tests/pdfgen.py` (test helper: `make_pdf(pages: list[str], *, encrypt: str | None = None, text_layer: bool = True) -> bytes`)

**Interfaces:**
- Produces: `Page(number: int | None, text: str)`; `extract(data: bytes, mime: str) -> list[Page]` (raises `ExtractError(user_message)`); `normalize(pages: list[Page]) -> list[Page]`; `Chunk(index: int, page: int | None, text: str, token_count: int)`; `chunk(pages, size, overlap) -> list[Chunk]`; `embed_passages(texts: list[str]) -> list[list[float]]`; `embed_query(text: str) -> list[float]`; `count_tokens(text: str) -> int`.

- [ ] **Step 1: Failing tests:** `test_extract_pdf_pages_numbered_from_1`, `test_extract_txt_cp1252_and_bom` (RF3), `test_normalize_dehyphenates_and_strips_repeated_headers` (a header/footer line on ≥ half of ≥ 3 pages goes; "Page n of m" goes; `exam-\nple` → `example`), `test_chunk_respects_size_and_overlap` (every chunk ≤ size tokens; consecutive chunks on a page share ≥ 1 sentence when overlap > 0), `test_chunk_keeps_page_numbers`, `test_chunk_never_empty` (blank pages → no chunks), `test_chunk_splits_overlong_sentence` (RF5), `test_embed_dims_and_normalised` (384, L2 norm ≈ 1), `test_query_and_passage_embeddings_rank_relevant_text_first`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ingestion_core.py` → FAIL (imports).
- [ ] **Step 3: Implement.** Extraction: pypdf `PdfReader`; TXT decodes `utf-8-sig`, then falls back to `cp1252`; NUL bytes → `ExtractError`. Chunking: paragraphs → sentences (regex on `[.!?]` + whitespace) → greedy windows; overlap carries trailing sentences totalling ≤ overlap tokens; oversize sentences are split on tokenizer offsets. Tokenizer loaded from the bundled `tokenizer.json` with truncation and padding off. `scripts/fetch_models.py` downloads into `api/models/`.
- [ ] **Step 4: Verify** full suite + ruff + mypy → pass.
- [ ] **Step 5: Commit** `feat(ingestion): extract, normalise, chunk and embed`

### Task 2: Upload, ingestion pipeline and read endpoints

**Files:**
- Create: `api/app/infrastructure/storage.py`, `api/app/modules/documents/{validation,repo,service,router,schemas}.py`, `api/app/modules/ingestion/pipeline.py`, `api/migrations/versions/0002_document_number.py`
- Modify: `api/app/modules/documents/models.py` (`doc_number`, unique `(organization_id, doc_number)`), `api/app/main.py` (router)
- Test: `api/tests/test_documents.py`

**Interfaces:**
- Consumes: Task 1 interfaces; `CurrentUser`, `require_admin`, `Db`, `ApiError` (M1).
- Produces: `validate_upload(filename, data, settings) -> Validated(mime, page_count, safe_name)`; `ingest(db, org_id, doc_id) -> IngestResult(status, chunk_count, error)`; `put_file/get_file` in storage; endpoints `POST /documents`, `GET /documents`, `GET /documents/{id}`, `GET /documents/{id}/chunks`, `GET /documents/{id}/file`.

- [ ] **Step 1: Failing tests:** `test_upload_pdf_ready_with_chunks` (201, READY, `code` `DOC-01`, chunks have pages), `test_upload_txt_ready`, `test_upload_rejects_renamed_exe`, `test_upload_rejects_oversize_413`, `test_upload_rejects_encrypted_pdf`, `test_upload_rejects_empty_400`, `test_duplicate_upload_409`, `test_concurrent_duplicate_upload_one_wins` (RF2), `test_ingest_scanned_pdf_fails_cleanly` (FAILED, "No extractable text (scanned PDF?)"), `test_ingest_failure_leaves_no_chunks` (RF4), `test_employee_cannot_upload_403`, `test_upload_requires_csrf`, `test_list_documents_paginates_and_filters`, `test_get_chunks_by_page`, `test_download_filename_header_is_safe` (RF1), `test_cross_org_document_404` (get, chunks, file).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Reject on `Content-Length` before reading when it exceeds the cap; read at most cap+1 bytes. Sniff: `%PDF-` for PDF; TXT must not start with a known binary magic and must decode; the extension must agree with the sniffed type. `doc_number` allocated as `max+1` under `pg_advisory_xact_lock` per org. Commit the PENDING row (and file) before ingesting so other viewers see progress. Embedding runs in the threadpool. Cursor = base64 of `created_at|id`, order `created_at DESC, id DESC`.
- [ ] **Step 4: Verify** full suite + ruff + mypy → pass.
- [ ] **Step 5: Commit** `feat(documents): upload with in-request ingestion, listing, chunks and download`

### Task 3: Retry, reaper and delete

**Files:** Modify `api/app/modules/documents/{service,router}.py`. Test: `api/tests/test_documents_lifecycle.py`.

**Interfaces:** Produces `reap_stale(db, org_id) -> int`; `POST /documents/{id}/retry`; `DELETE /documents/{id}`.

- [ ] **Step 1: Failing tests:** `test_retry_only_from_failed` (READY → 409 `not_retryable`; FAILED → re-ingested, attempts 2), `test_stale_processing_reaped_to_failed` (`updated_at` −11 min → list shows FAILED "Processing was interrupted. Retry."), `test_delete_removes_chunks` (204; chunks and file rows gone), `test_demo_seeded_doc_delete_forbidden` (403 `demo_restricted`), `test_employee_cannot_delete_or_retry_403`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify.** **Step 5: Commit** `feat(documents): retry from failed, reap stale processing, delete`.

### Task 4: Demo documents, seed ingestion and container model bundling

**Files:** Create `api/app/cli/demo_docs/*.txt` (8 authored synthetic documents; files named `*.pdf.txt` are rendered to PDF with `---page---` page breaks), `api/app/cli/pdf.py` (minimal text-to-PDF writer used by the seed; `tests/pdfgen.py` re-exports it). Modify `api/app/cli/seed.py` (`seed_demo_documents(db, org) -> int`, idempotent by checksum, `is_seeded=true`), `docker/api.Dockerfile` (fetch models at build), `scripts/smoke_compose.sh` (demo docs READY via `:3000`). Test: `api/tests/test_demo_docs.py`.

- [ ] **Step 1: Failing tests:** `test_seed_demo_documents_ready_and_idempotent`, `test_demo_docs_are_labelled_synthetic`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.**
- [ ] **Step 4: Verify from clean:** `docker compose down -v && docker compose build --no-cache && docker compose up -d --wait && scripts/smoke_compose.sh` → SMOKE PASSED; record the seed ingestion time (< 60 s DoD).
- [ ] **Step 5: Commit** `feat(demo): authored policy documents ingested by the seed`
