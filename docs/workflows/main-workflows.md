# Processing and data flow

## PDF to searchable evidence

```mermaid
flowchart LR
  PDF[Original PDF] --> Native[Native page extraction]
  Native --> Usable{Usable native text}
  Usable -->|Yes| Page[Page text and provenance]
  Usable -->|No and worker OCR enabled| OCR[Bounded rasterization and Tesseract]
  OCR -->|Recognized| Page
  Usable -->|No OCR path| Skip[Skipped page]
  OCR -->|No usable result| Skip
  Page --> Chunk[Page-local chunks with original excerpts]
  Chunk --> Encode[Embedding]
  Encode --> Index[(Memory, demo index or Qdrant)]
```

[Extraction](../../src/ingestion/pdf.py) numbers physical pages from one. [Chunking](../../src/ingestion/chunks.py) normalizes searchable text and retains the source excerpt. [OCR](../../src/ocr/service.py) provides a worker fallback for selected pages. The standalone demo and CLI use native extraction; scanned PDFs may yield no evidence on those paths.

Persistent registration stages and hashes a bounded PDF upload, then creates document and job records transactionally. Duplicate detection is per owner and content hash. The [worker](../../src/ingestion/worker.py) claims jobs by lease and indexes deterministic points for a revision before publishing it as ready. Retries distinguish input failures from recoverable adapter failures. Deletion makes the document ineligible for search, and [cleanup](../../src/documents/adapters/ingestion.py) and the [deletion service](../../src/documents/service.py) coordinate removal of assets and vectors. Old citations retain their source snapshot and become unavailable.

## Persistent background processing

```mermaid
flowchart LR
  Queue[(PostgreSQL)] -->|Lease ingestion job| Load[Read stored PDF]
  Load --> Extract[Extract, chunk and embed]
  Extract --> Upsert[Upsert revision points]
  Upsert -->|Success| Ready[Publish ready revision]
  Extract -->|Failure| Outcome[Retry or mark failed]
  Upsert -->|Failure| Outcome
  Queue -->|Pending cleanup| Delete[Remove file and vectors]
  Delete -->|Success| Complete[Finalize catalog deletion]
  Delete -->|Failure| Backoff[Retry cleanup]
```

The [runner](../../src/ingestion/runner.py) polls PostgreSQL for ingestion and cleanup work. In accounts mode it reserves page usage against a stable job ID. The demo's thread executor instead holds short-lived job results in process.

## Question to cited answer

```mermaid
flowchart LR
  Ask[Question] --> Scope[Select search corpus and eligible revisions]
  Scope --> Search[Embed query and retrieve passages]
  Search --> Budget[Bound the evidence context]
  Budget --> Model[Generate or extract answer]
  Model --> Check{Validate output and source IDs}
  Check -->|Valid answer| Cite[Resolve server-side citations]
  Check -->|Insufficient evidence| Empty[Abstain]
  Check -->|Invalid output| Error[Provider error]
  Cite --> Out[Terminal or browser response]
  Empty --> Out
```

The CLI and benchmark use exact cosine ranking in memory. The demo ranks vectors from its saved model-specific index and retrieves independently for each question. Persistent conversations search current ready revisions belonging to the requester and can include bounded prior conversation context. The [answer application](../../src/answers/application.py) validates the provider response and resolves citations from the passages it selected. Valid IDs establish source membership; semantic support still requires [evaluation](../evaluation.md). Extract-only and search-only CLI commands terminate before generation.

Evaluation consumes a versioned manifest and labeled cases, writes predictions and configuration, then scores results separately. The checked-in [baseline](../../reports/m3-v3/baseline-report.json) measures retrieval; it leaves answer correctness and citation support unevaluated.

See [sequence diagrams](sequence-diagrams.md), [storage](../database/schema.md), and [data contracts](../architecture.md).
