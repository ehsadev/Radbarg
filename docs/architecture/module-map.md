# Module inventory

This inventory covers every package listed in [the build configuration](../../pyproject.toml). Arrows show calls or adapter use across capabilities.

```mermaid
flowchart LR
  CLI[CLI] --> Eval[Evaluation]
  CLI --> Extract[Ingestion]
  Demo[Demo] --> Extract
  Eval --> Search[Retrieval]
  CLI --> Search
  Demo --> Search
  API[FastAPI composition] --> Docs[Documents]
  API --> Chat[Conversations]
  API --> ID[Identity]
  Chat --> Search
  CLI --> Answer[Answers]
  Demo --> Answer
  Chat --> Answer
  Answer --> Provider[Model provider port]
  Chat --> Access[Entitlements and hosted catalog]
  Worker[Ingestion runner] --> Extract
  Worker --> OCR[OCR]
  Worker --> Docs
  Worker --> Access
  API --> Admin[Administration]
  API --> Settings[Provider settings]
  API --> Provider
  Docs --> Extract
  Chat --> Docs
  Chat --> Settings
  Billing[Billing router and service] -.->|Subscription state via PostgreSQL| Access
  Admin -.->|Grant state via PostgreSQL| Access
```

| Module and source | Responsibility | Inputs | Outputs | Dependencies | Consumers and communication | Status |
| --- | --- | --- | --- | --- | --- | --- |
| [api](../../src/api) | Environment-driven ASGI composition and static account UI serving | Environment, HTTP | Routes and assets | FastAPI, SQLAlchemy, capability services | Uvicorn calls factory; browsers and API clients use HTTP | Implemented |
| [cli](../../src/cli) | Extract, search, optionally answer, and evaluate | Arguments, paths, environment | Terminal output and evaluation artifacts | Python CLI, dotenv, ingestion, retrieval, answers, providers, evaluation | Shell calls installed script or module | Implemented |
| [demo](../../src/demo) | Standalone workspace, local library and model selection | Browser requests, PDF bytes, questions, model IDs | Pollable job results, PDFs, stage previews, citations | Standard library HTTP server, shared RAG code, optional OpenRouter | JavaScript calls loopback HTTP; service calls Python adapters | Implemented |
| [documents](../../src/documents) | Register, list, resolve, delete and index owned documents | Owner UUID, PDF stream, job and revision metadata | Catalog records, jobs, files and vector payloads | FastAPI edge, SQLAlchemy, local files, Qdrant REST | API and worker call use cases and adapter ports | Implemented |
| [ingestion](../../src/ingestion) | Extract page text, normalize, chunk, encode and process jobs | PDF bytes, page text, leased job | Pages, passages, vectors and state transitions | PyMuPDF, tokenizers, Hugging Face Hub, ONNX Runtime, OCR and queue/index ports | CLI, demo, evaluation and worker call Python functions | Implemented |
| [ocr](../../src/ocr) | Bounded rasterization and text recognition | Selected physical pages, OCR configuration | Recognized text and provenance | PyMuPDF, Tesseract subprocess | Persistent worker calls via stored PDF extractor | Implemented |
| [retrieval](../../src/retrieval) | Rank passages in memory or query eligible persistent revisions | Question, embedder, passages or owner | Ranked source hits | NumPy, embedding and persistent search ports | CLI, evaluation and conversation answerer call Python service; demo has its own stored-vector ranking | Implemented |
| [answers](../../src/answers) | Select bounded evidence, validate output, resolve citations | Question, ranked passages, provider | Answer with citations, abstention or typed error | Provider port and source contracts | CLI, demo and persistent answerer call Python application functions | Implemented |
| [conversations](../../src/conversations) | Own conversation history and persist question/answer turns | Owner, conversation ID, message content | Messages and citation snapshots | PostgreSQL repository, retrieval, answers, account usage | API uses HTTP router; policy and model adapters are called in-process | Implemented |
| [identity](../../src/identity) | Authenticate, link identities and manage sessions | Email, OIDC callback, cookies or opaque token | Internal account UUID, session and browser responses | PostgreSQL, Google OIDC, SMTP | API resolves principals through service; browser uses auth routes | Implemented |
| [providers](../../src/providers) | OpenAI-compatible HTTP and encrypted personal settings | Bounded context or endpoint origin, model and secret | Provider text or redacted settings | Requests, Fernet, PostgreSQL | CLI/demo/API call model adapter; optional account router persists settings | Partial for personal execution |
| [entitlements](../../src/entitlements) | Resolve access and reserve usage | Account, UTC time, quota, operation ID | Effective limits and reservation decisions | PostgreSQL subscriptions, grants and usage | API and worker call Python policy/store | Implemented |
| [hosted_models](../../src/hosted_models) | Resolve server-configured model access | Model and account entitlement | Authorized model or denial | Entitlement contract | Account answerer calls catalog in-process | Implemented |
| [administration](../../src/administration) | Account lookup, grants and support status | Authorized actor, target, operation | Account/grant result and audit records | FastAPI edge, PostgreSQL | Optional API router calls transactional service | Implemented when configured |
| [billing](../../src/billing) | Verify and apply normalized subscription events | Raw event and verification adapter | Idempotent event outcome and subscription updates | Verifier port, PostgreSQL | Optional router and controlled tests call service; server factory leaves router unmounted | Partial |
| [evaluation](../../src/evaluation) | Validate corpus, run retrieval cases and score predictions | Manifest, cases, PDFs, predictions | Validation, JSONL predictions, configuration and scores | Ingestion, retrieval, dataset contracts | CLI calls Python functions | Implemented |

## Critical dependencies and execution costs

| Boundary | Source-observed dependency or cost |
| --- | --- |
| API and worker | Both require PostgreSQL and share the PDF root and Qdrant collection. PostgreSQL readiness gates retrieval. Embedding dimension and model must agree. |
| Persistent conversation | One HTTP request waits for context lookup, vector search, optional provider generation and persistence. Response time depends on the database, Qdrant and configured provider. |
| Worker | The runner loads E5 before polling and checks ingestion and cleanup serially within each process. OCR adds recognition time for selected pages. |
| Standalone demo | One active operation in its in-process executor. Restart preserves PDFs and indexes but loses transient job progress. |

Production throughput, queue saturation and provider latency are **Not verified in the current repository.** See [system architecture](overview.md), [processing workflows](../workflows/main-workflows.md), and [evaluation protocol](../evaluation.md).
