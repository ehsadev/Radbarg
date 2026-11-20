# M4 · API and persistence

**Status:** Planned.  
**Depends on:** [M3](03-evaluation.md).

**Goal:** Move the local baseline behind a FastAPI document API with durable metadata, ownership and persistent retrieval.

## Requirements

Use PostgreSQL for ownership and status, Qdrant for a rebuildable search index and a durable file location for original PDFs. Support the document lifecycle, bounded ingestion and safe retries. See [API and persistence](../architecture.md#api-and-persistence).

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 04.1 | API consumers, identity decision and relational schema proposal. | Type-checked route contracts, authorization boundary and Alembic migrations. | Apply migrations to a clean PostgreSQL instance and validate request and response contracts. |
| 04.2 | Document upload and authenticated owner. | Owner-scoped upload, listing and status routes with durable document registration. | Test invalid or oversized uploads, duplicate rules and denied access from another owner. |
| 04.3 | Registered document, job and index revision. | Retryable ingestion with deterministic vectors and searchable ready documents. | Interrupt indexing, retry the same job and verify one active revision. Confirm unfinished vectors are unavailable. |
| 04.4 | Query and authorized ready documents. | Qdrant search with server-side ownership and eligibility filters. | Verify results against the local baseline and test that another user's chunks stay out of results. |
| 04.5 | Document deletion request and a recoverable cleanup failure. | Document immediately excluded from future retrieval and pending cleanup retried. | Test partial failure, repeated deletion and eventual cleanup of stored file and vectors. |

- [ ] 04.1 Establish schema, owner boundary and migrations.
- [ ] 04.2 Implement and verify upload, list and status.
- [ ] 04.3 Implement and verify retryable ingestion.
- [ ] 04.4 Verify owner-scoped persistent retrieval.
- [ ] 04.5 Verify deletion and cleanup.

## Activity and review

Implementation and checks are pending. The first review covers identity, public API contracts and the ingestion job design.
