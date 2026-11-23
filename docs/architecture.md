# Architecture

This document describes the target design. The [roadmap](roadmap.md) distinguishes implemented capabilities from planned work.

## Local baseline

Start with a single-user CLI and a small set of text-based Persian and English PDFs. Build the baseline in direct Python so extraction, ranking and generation can each be inspected independently.

```mermaid
flowchart LR
    PDF["Local PDF files"] --> Pages["Validate and extract pages"]
    Pages --> Chunk["Normalize for search and split by page"]
    Chunk --> Embed["Embed passages"]
    Embed --> Index["Searchable vectors and source metadata"]
    Question["Question"] --> Query["Embed query"]
    Query --> Rank["Rank passages by cosine similarity"]
    Index --> Rank
    Rank --> Context["Select passages within the context budget"]
    Context --> LLM["Generate an answer with source IDs or abstain"]
    LLM --> Cite["Resolve citations from server data"]
```

### Ingestion contract

- Extract pages with PyMuPDF. Preserve the **one-based physical page number**
  and the raw extracted text. The local document ID is SHA-256 of the PDF bytes.
  The display name is the filename.
- When several local PDFs are supplied to one search, deduplicate documents by
  this content-derived document ID before chunking and ranking. Keep the first
  supplied filename as the display name for duplicate content.
- Keep each chunk in one document and one physical page. Its ID combines the
  document ID, page number and start/end character offsets in raw page text.
  The excerpt is the raw slice. Apply Unicode compatibility normalization,
  Persian letter and digit mapping, and whitespace normalization to search
  text and queries.
- Chunk against the E5 tokenizer with a 256-token default budget including the
  passage prefix and special tokens. Overlap up to 24 source words within a
  page. Use the generation tokenizer to budget context when generation is added.
- Distinguish invalid, encrypted and empty documents from files that appear to require OCR. Keep usable pages in partially extractable PDFs and record skipped pages. OCR and complex layout extraction are follow-on work.

### Query contract

- Encode queries and passages with their E5 prefixes. The local baseline uses a
  [pinned multilingual E5 small ONNX export](https://huggingface.co/intfloat/multilingual-e5-small/commit/ccc66d3bcd826f577e26b9a4072cc5fe3a7ad6a3)
  on CPU with masked mean pooling. Reject inputs over 512 tokens and rank by
  exact cosine similarity in memory. Report results by language before drawing
  conclusions about Persian or cross-language retrieval.
- Pass only bounded excerpts with stable source IDs to the LLM. Return structured answer text, an insufficiency flag and cited source IDs. Resolve those IDs against the supplied context. A source in the API response has `document_id`, `document_name`, `page_number`, `chunk_id` and `excerpt`.
- Check citation IDs mechanically. Assess whether the excerpt supports the corresponding answer claim during evaluation. Use a distinct error for invalid provider output or timeouts. Insufficient context is a normal result with no unsupported claims.
- M2 generation contract: request input is a question plus ranked passages carrying `chunk_id`, `document_id`, `document_name`, one-based `page_number`, and raw `excerpt`. Select whole passages in ranking order under a generation-token budget. Provider JSON is exactly `{ "answer": string, "insufficient_evidence": boolean, "citation_ids": string[] }`. Resolve citation IDs only against supplied passages; return resolved source metadata. Abstention has an empty answer and citations list. Invalid provider output, unknown citation IDs, and timeouts are typed errors, separate from abstention.
- The application controls instructions and authorization. Treat PDF text and conversation history as input data. Give the answer model only the excerpts needed for the question and no privileged tools.

## Local browser demo

The local portfolio workspace uses the same page and citation contracts as the
CLI. The HTTP adapter binds to loopback, validates the browser origin and
queues one active operation. The demo service owns model selection and the
ingestion and question workflows. Original PDFs and model-specific indexes
persist in the configured local data directory.

The browser polls a short-lived job record and renders real stage events. It
gets a bounded preview of the chunk, vector or retrieved passages, plus the
resolved citations. Switching embeddings creates a separate index on demand
and uses the same model for the selected PDFs and question. An optional
server-configured model allowlist controls external answer generation. The
browser never receives provider credentials. The chat display keeps its
messages for the current page session. Each question retrieves independently.

The demo exposes a fixed list of free OpenRouter models when a key is
configured. The loopback settings endpoint accepts temporary keys and
returns model IDs and labels. Online embeddings send separate document
and query inputs, validate vector dimensions, and use an index namespace
keyed by model and dimensions.

This loopback demo configuration is separate from the planned account product. The product supports two provider modes:

| Mode | Configuration and access |
|---|---|
| User-provided compatible API | The user supplies an OpenAI-compatible base URL, model ID and API key. The settings can be customized per account. |
| Radbarg hosted models | Radbarg configures the available model endpoints, including NVIDIA models. Access is granted by the account's active subscription and does not require a user API key. |

The provider adapter maps both modes to the same internal generation and embedding contracts. Persist user keys encrypted with a managed encryption key, return only a redacted configured/not-configured state, and exclude keys from logs, traces and errors. Validate user-provided endpoints and outbound destinations to prevent server-side request forgery. Enforce provider and model allowlists, usage quotas and subscription entitlements on the server. Users of hosted models cannot override the endpoint or model identifier from request data. Record which provider mode and model handled a request without recording credentials.

## API and persistence

Introduce persistence after the local evaluation baseline. Keep a modular monolith with FastAPI/Pydantic at the HTTP boundary, SQLAlchemy/Alembic for relational persistence, Qdrant for search, and a provider adapter for language model calls.

| Component | Responsibility |
|---|---|
| File storage | Original PDFs addressed by an internal storage key. Use a local volume for the first Compose deployment. |
| PostgreSQL | Users, ownership, document status, processing jobs, conversations and messages. |
| Qdrant | Rebuildable search index with vector, chunk ID, document ID, owner ID, page and excerpt payload. |
| Provider adapter | Translate the internal generation request and validate the provider response. Keep API credentials and timeout settings at this boundary. |

| PostgreSQL entity | Key fields and constraints |
|---|---|
| `users` | UUID primary key and unique identity subject. |
| `documents` | UUID, owner FK, storage key, original filename, SHA-256 digest, status and timestamps. Duplicate policy is scoped to the owner. |
| `ingestion_jobs` | UUID, document FK, index revision, state, attempt count and last error. Ensure one job per document revision. |
| `conversations` | UUID, owner FK and timestamps. |
| `messages` | UUID, conversation FK, role, content, status and timestamps. Decide citation persistence and deletion behavior together before this schema lands. |

The first API release is a local, single-user deployment. Resolve one configured `RADBARG_LOCAL_OWNER_ID` to a stable owner row at startup; never accept an owner ID from request data. This is a development boundary, not production authentication. Before multi-user exposure, replace it with OIDC/JWT validation and derive the owner from the verified subject.

The document catalog owns document identity, ownership and processing status. Its Python contracts live in `documents.contracts`, while document registration and owner-scoped reads are application use cases in `documents.service`. FastAPI resolves the configured owner at startup through the `OwnerRegistry` port and calls the application service. The PostgreSQL adapter implements catalog and owner-registry ports; the file adapter implements durable storage. Neither HTTP routes nor application use cases depend on SQLAlchemy rows. The PostgreSQL adapter stores the configured UUID as the user ID and reserves the identity subject `local:<uuid>` for that row. The FastAPI dependency reads the resolved UUID from application state.

The document registration use case owns the sequence of content hashing, duplicate lookup, durable file storage and catalog registration. The file adapter copies bounded chunks to a temporary file, enforces the size limit, hashes during the copy, flushes the completed file and atomically renames it into place. The database enforces owner-scoped digest uniqueness; the PostgreSQL adapter inserts the document and its first ingestion job in one transaction. If a concurrent request wins the uniqueness race, the adapter returns that document and the use case removes the losing staged file. FastAPI validates the upload signature and runs synchronous storage and database work in a worker thread. Catalog reads return immutable Python records rather than ORM objects.

Apply the initial schema with `uv run --locked alembic upgrade head` using `RADBARG_DATABASE_URL` set to a `postgresql+psycopg://` URL. The API composition function `api.app.create_app` takes the configured owner UUID string and a SQLAlchemy engine for the migrated database.

The first document API slice exposes upload, listing and status under `/documents`; upload returns `202 Accepted` with the document ID and `queued` status. Use cursor pagination with a bounded page size. Scope duplicate detection to the owner and SHA-256; an existing non-deleted document is returned rather than enqueued again. Keep deletion and conversation routes in later slices.

A duplicate upload response carries the existing document's current status. List requests default to 20 documents and accept limits from 1 through 100. The initial schema enforces one document per owner and SHA-256. Revisit that constraint with the deletion lifecycle in step 04.5.

Ingestion is an independently runnable worker polling PostgreSQL jobs. Upload streams to local durable storage with a byte limit, then commits document and job metadata. A document is searchable only after all vectors for its revision are upserted and PostgreSQL marks it ready. Retries reuse deterministic point IDs derived from document/revision/chunk IDs. Store errors as bounded, sanitized codes, not raw exception text or document contents. Qdrant is rebuildable and never the ownership authority.

The persistent conversation capability owns conversation use cases and delegates persistence and generation through repository/answerer ports. The HTTP routes only validate payloads, derive the configured owner and serialize results. History stores immutable citation snapshots with the original document ID, page, excerpt and native/OCR provenance. Deleting a document immediately marks its citations unavailable; snapshots remain visible in history, and assistant turns with unavailable citations are omitted from later answer context. Retrieval filters Qdrant by the current PostgreSQL ready document revisions and rechecks eligibility after search.

### Package layout

Use a feature-oriented modular monolith. `src/` is the only source root; each top-level package is a capability boundary:

```text
src/
├── documents/       # contracts, application service, HTTP, persistence/file adapters
│   └── adapters/
├── ingestion/       # PDF extraction, normalization/chunking, embedding interface
├── retrieval/       # ranking and retrieval service
├── answers/          # prompt/context rules, answer validation, citation resolution
├── providers/       # OpenAI-compatible provider adapter
├── evaluation/      # dataset validation, benchmark execution, scoring
├── demo/            # local browser demo and its static assets
├── api/             # FastAPI composition root
└── cli/             # command-line adapter and module entry point
```

Each capability keeps its own `service.py` or application module. Avoid a global `services/` package: it groups unrelated business rules by technical role and hides the capability boundary. For example, document registration lives in `documents.service`, while retrieval lives in `retrieval.service`. The build explicitly packages the capability modules, and the installed `radbarg` command enters through `cli.main`.

Each capability owns its application contracts and use cases; framework and vendor details stay in adapters. The document slice follows this dependency direction:

```text
FastAPI routes (driving adapter)
        ↓
documents.service (application use cases) → contracts (domain contracts)
        ↓                                      ↑
PostgreSQL catalog / local file store (driven adapters implement ports)
        ↑
create_app (composition root wires concrete adapters)
```

Keep request and response schemas at the HTTP edge, persistence rows inside `documents.adapters`, and domain/application records framework-free. Keep provider HTTP, credentials, timeouts and response envelopes in `providers`; `answers.application` owns prompt selection, output validation and citation resolution behind the `AnswerProvider` port. Add a separate module or abstraction only when a real capability boundary or alternate adapter exists. Preserve the local CLI and browser demo as separate driving adapters over the shared PDF, retrieval and answer logic; do not force demo-specific workflows into the persistent document catalog.

### Reliability and access boundaries

- Enforce upload limits, parse within bounded resources and keep credentials, document text and API keys out of logs. Distinguish a permanent input failure from a retryable infrastructure failure.
- Use PostgreSQL to authorize the owner and active document revision. Filter on the server-derived owner and eligible document IDs in Qdrant. Document processing state gates availability for retrieval.
- Use deterministic vector IDs for a document revision and a retryable processing job. Mark a revision ready after its index update succeeds. Make deletion immediately ineligible for future retrieval and retry file/vector cleanup after partial failure.
- Before exposing the API, test cross-user access, interrupted ingestion, repeated jobs and deletion with previously cited content. Ensure conversation responses enforce the chosen deletion policy.

## Multi-user product direction

The next product stage builds on the document catalog as a modular monolith. Identity, document processing, billing and administration are separate application modules with explicit interfaces and shared PostgreSQL ownership IDs. The HTTP layer remains an adapter. Provider-specific OAuth, mail and payment SDKs stay in infrastructure adapters.

### Identity and access

- Support Google sign-in through OIDC and passwordless email sign-in with a short-lived, single-use verification link. Normalize email addresses and require verification before enabling an account.
- Keep one internal UUID user ID regardless of sign-in method. Store external identities as provider and subject pairs with a unique constraint. Never use email alone as a durable Google identity key.
- Use secure, HTTP-only, same-site session cookies for the browser and CSRF protection on state-changing routes. Validate OAuth state and nonce. Resolve every document owner from the session, never from request fields.
- Support linking a verified email identity to Google only after proving control of both identities. Define account recovery, session expiry and revocation before public release.
- Replace the local owner startup dependency before enabling multi-user routes. Exercise authorization across users on every document and admin operation.

The account API factory resolves document and conversation ownership from an
opaque bearer session and rejects requests without a valid session. The existing
local factory still resolves its configured startup owner. The identity domains
bind email-link proofs to the initiating account and bind OIDC state to the
initiating browser. The OIDC code exchange uses a persisted PKCE verifier and
checks the returned nonce. PostgreSQL stores token digests and uses conditional
updates for single-use challenges. The opt-in account entry point attaches
browser email and Google routes, checks the configured Origin for cookie-based
mutations, and resolves ownership from the persisted session. SMTP and Google
are configurable adapters. Local acceptance uses controlled substitutes.

### OCR ingestion

- Keep text extraction as the first attempt. Detect pages with little or no usable extracted text and schedule only those pages for OCR, preserving usable native text on other pages.
- Run OCR in a bounded worker with page, pixel, time and memory limits. Treat PDF text and OCR output as untrusted input. Record OCR engine, language configuration and page-level outcome for repeatability.
- Preserve document ID, one-based physical page, raw page excerpt and chunk offsets through OCR, chunking, indexing, retrieval and citation resolution. Keep OCR-derived text distinguishable in provenance.
- Support Persian and English OCR language configuration. Measure character and word error on a representative scanned-PDF set before selecting defaults. OCR quality remains an explicit limitation for low-resolution scans and complex layouts.

### Plans, gifts and test access

- Model subscription plans, account entitlements and billing events separately. Enforce quotas from server-side entitlements, with limits defined for file size, storage, pages and processing volume.
- Treat a payment provider as an adapter. Verify webhook signatures, record provider event IDs uniquely, and make event processing idempotent. Never grant paid access from a browser redirect alone.
- Represent gifted access with an auditable grant carrying issuer, recipient, reason, start time, expiry and revocation state. Keep a separate, time-bounded test entitlement that can be granted and revoked by an authorized administrator.
- Define renewal, cancellation, expiry, failed payment, refund and overlapping grant precedence before integrating live payment collection.
- Current precedence is active subscription, then gift, then test grant. Access is loaded from PostgreSQL. Usage reservations use a UTC monthly window and a unique operation ID per account and quota. A transaction serializes concurrent reservations, and the worker reuses the persisted ingestion job ID across retries. Hosted answers reserve an answer before invoking the provider. Billing reserves event IDs and serializes changes to each subscription; a signed test adapter exercises the HTTP route locally.
- An active subscription grants access to the Radbarg-hosted model catalog without a user API key. A user-provided compatible endpoint is configured with the user's base URL, model ID and secret API key. Apply account-level storage and model configuration boundaries, and enforce hosted-model usage against the subscription entitlement.

### Administration and audit

- Use explicit permission checks for administrative actions and a separate role or permission mapping. No account may grant itself admin privileges.
- Record security-relevant changes to users, roles, entitlements, document status and administrative grants in an append-only audit record with actor, target, action, timestamp and safe metadata.
- Start with narrowly scoped administration operations for account lookup, access grants and support status. Avoid exposing document contents or provider secrets by default.
- PostgreSQL persists admin-generated grants and typed audit records in a shared transaction. An audit trigger rejects updates and deletes. The local account API can mount admin routes using configured administrator account IDs.

## Decisions to revisit with evidence

- Review PyMuPDF licensing before choosing the repository license and distribution model. Run text quality checks before committing to layout or OCR tooling.
- Measure chunk size, overlap, ranking cutoffs and evidence coverage before adding hybrid search, reranking or other retrieval stages.
- Decide conversation citation persistence and deletion semantics before adding conversation tables.
