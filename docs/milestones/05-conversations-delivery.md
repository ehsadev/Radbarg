# M5 · Conversations and delivery

**Status:** Complete. Steps 05.1–05.4 implemented and reviewed.
**Depends on:** [M4](04-api-persistence.md).

**Goal:** Deliver an isolated conversation flow with a reproducible local setup, evaluated examples and documented limitations.

## Requirements

Persist conversations and messages under the authenticated owner. Support follow-up questions, validated citations and a clear policy for history when a source document is deleted. Run the app from a clean Docker Compose setup.

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 05.1 | Authenticated user and conversation lifecycle requirements. | Create, ask and history endpoints backed by persistent messages. | Test validation, missing conversations and access denial across users. |
| 05.2 | Prior dialogue, follow-up question and eligible source documents. | Context-aware search and cited answer limited to accessible evidence. | Verify a follow-up that depends on prior dialogue and history behavior after a source is deleted. |
| 05.3 | Application and service configuration. | Docker Compose setup with migrations, durable storage and setup instructions. | Start from clean volumes, ingest public samples and answer through the API. |
| 05.4 | Actual evaluation report, reproducible examples and final test results. | Portfolio README, demo and documented limitations. | Re-run setup and the final suite. Verify that published claims match recorded measurements. |

- [x] 05.1 Implement and verify conversation routes.
- [x] 05.2 Verify follow-ups and deleted-source behavior.
- [x] 05.3 Verify Compose startup and upload-to-answer pipeline.
- [x] 05.4 Review delivery materials and evaluation claims.

## Activity and review

**2026-11-21 · Implemented 05.1–05.2.** Added owner-scoped PostgreSQL conversation/message/citation records, create/list/history/ask endpoints, context-aware follow-up retrieval, and immutable citation snapshots. Deleted sources remain visible in history as unavailable; answer generation omits prior assistant messages with unavailable citations. PostgreSQL tests verify owner isolation and citation retention after deletion; offline tests verify follow-up context, citation validation and limits. Next verify a clean Docker Compose startup and upload-to-answer flow with controlled generation provider.

**2026-11-21 · Verified 05.3 and conversation HTTP contract.** Rebuilt the isolated Docker Compose API/worker images from the current lockfile, applied migrations, and confirmed PostgreSQL/Qdrant health, API startup and OpenAPI HTTP 200. Uploaded `fa-observatory.pdf` through the API and observed `queued` → `ready`. Compared live Qdrant results with local exact search using the same E5 model: top two chunk IDs, pages and scores matched. Exercised persistent conversation retrieval and citation storage using a controlled provider; answer returned a validated page 1 citation. Added an offline HTTP test for create/ask response serialization. A real Tesseract run on a synthetic English image PDF preserved page 1 and OCR provenance but missed the end of a line; OCR quality is not claimed. Ruff, format, mypy passed; full suite: 79 passed, 4 opt-in database integration cases skipped without a database URL. All four passed separately against disposable PostgreSQL 17. Next: 05.4 delivery review and accurately document remaining product scope.

**2026-11-21 · Completed 05.4 delivery review.** Added the measured M3 retrieval-only baseline to the README: Recall@5 0.519 over 52 frozen cases, with cross-language recall 0.038; generation, correctness and citation support were not run and are explicitly not claimed. Recorded the slower 128-token comparison without presenting it as an improvement. Updated README and architecture for persistent conversations, citation availability and bounded OCR, and aligned roadmap counts. M5 is complete; M6 is the next milestone. Final validation is recorded in the handoff activity below.

**2026-11-21 · Final validation.** `uv sync --locked`, repository-wide `uv run --locked ruff check .`, `uv run --locked ruff format --check .` and `uv run --locked mypy` passed. With `RADBARG_TEST_DATABASE_URL` set to the disposable PostgreSQL 17 database, `uv run --locked pytest -q` passed all **83 tests**, including all four database integration cases. `git diff --check` was run and trailing whitespace in this file was removed. The Compose API, worker, PostgreSQL and Qdrant remain running; upload, indexing, Qdrant/baseline comparison and controlled-provider citation flow were verified.
