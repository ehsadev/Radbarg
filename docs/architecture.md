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

The first API slice covers upload, listing, details/status and deletion under `/documents`, and create, ask and history under `/conversations`. Return a document ID and processing status on accepted upload. Model open questions such as pagination, authentication, and history retention with the first consumers before locking the public contract.

### Package layout

`src/radbarg/cli.py` owns CLI parsing. Put extraction, chunking, embeddings and ranking in focused modules under `src/radbarg/` as M1 introduces them. Keep tests in `tests/`. As HTTP and persistence arrive, group their code under `src/radbarg/api/` and `src/radbarg/storage/`, with Alembic migrations alongside the application package at repository level.

### Reliability and access boundaries

- Enforce upload limits, parse within bounded resources and keep credentials, document text and API keys out of logs. Distinguish a permanent input failure from a retryable infrastructure failure.
- Use PostgreSQL to authorize the owner and active document revision. Filter on the server-derived owner and eligible document IDs in Qdrant. Document processing state gates availability for retrieval.
- Use deterministic vector IDs for a document revision and a retryable processing job. Mark a revision ready after its index update succeeds. Make deletion immediately ineligible for future retrieval and retry file/vector cleanup after partial failure.
- Before exposing the API, test cross-user access, interrupted ingestion, repeated jobs and deletion with previously cited content. Ensure conversation responses enforce the chosen deletion policy.

## Decisions to revisit with evidence

- Review PyMuPDF licensing before choosing the repository license and distribution model. Run text quality checks before committing to layout or OCR tooling.
- Measure chunk size, overlap, ranking cutoffs and evidence coverage before adding hybrid search, reranking or other retrieval stages.
- Choose identity, persistence for citation history, provider and job execution strategy when their corresponding milestones begin.
