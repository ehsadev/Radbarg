# Integrations

These adapters are observed in the application. The [runtime guide](../deployment/deployment-guide.md) lists the settings and the [security model](../security/security-model.md) describes what data crosses each boundary.

```mermaid
flowchart LR
  subgraph App[Radbarg processes]
    Auth[Account API]
    Worker[Persistent worker]
    Demo[Standalone demo]
    Gen[Configured generation adapter]
    E5[Local E5 encoder]
  end
  subgraph Services[External services]
    Google[Google OIDC]
    Mail[SMTP]
    Router[OpenRouter]
    Model[Compatible model API]
    Hub[Hugging Face Hub]
  end
  Auth <-->|Authorization code and claims| Google
  Auth -->|Email links| Mail
  Demo -->|Optional chunks and queries| Router
  Gen -->|Question and bounded context| Model
  E5 -->|Model artifact fetch on cache miss| Hub
  Worker --> E5
  Worker -->|Rasterized pages| Tesseract[Local Tesseract subprocess]
```

| Dependency | Use and data exchanged | Source |
| --- | --- | --- |
| PyMuPDF | Reads original PDFs, extracts text and renders selected pages for OCR | [PDF extraction](../../src/ingestion/pdf.py), [OCR](../../src/ocr/service.py) |
| Tesseract | Worker subprocess recognizes rasterized pages; container installs English and Persian packs | [OCR adapter](../../src/ocr/service.py), [Dockerfile](../../Dockerfile) |
| Hugging Face Hub, tokenizers, ONNX Runtime | Downloads pinned multilingual E5 artifacts when absent; tokenizes and runs inference on CPU | [E5 encoder](../../src/ingestion/embeddings.py) |
| PostgreSQL via SQLAlchemy and psycopg | Canonical ownership, job leases, history, identity and policy state; Alembic manages schema | [migrations](../../migrations/versions), [document adapters](../../src/documents/adapters) |
| Qdrant HTTP | Rebuildable vectors and passage payloads; search is restricted to PostgreSQL-authorized revisions | [Qdrant adapters](../../src/documents/adapters/ingestion.py) |
| OpenAI-compatible HTTP | Sends bounded generation context and receives structured answer text; CLI/demo and persistent app use configured adapters | [provider adapter](../../src/providers/openai_compatible.py), [API composition](../../src/api/server.py) |
| OpenRouter | Demo-only online model choices and in-memory key rotation; embedding requests send text chunks or queries | [demo adapter](../../src/demo/openrouter.py), [model selection](../../src/demo/models.py) |
| Google OIDC | Browser authorization and code callback; server exchanges the code and validates identity claims | [Google adapter](../../src/identity/google.py), [OIDC flow](../../src/identity/oidc.py) |
| SMTP | Sends passwordless sign-in and linking messages through configured SMTP SSL | [mail adapter](../../src/identity/mail.py) |
| Payment boundary | A verifier port normalizes provider events. Controlled tests exist; live provider selection and webhook wiring are release work | [billing service](../../src/billing/service.py), [M6 plan](../milestones/06-delivery-plan.md) |

Live Google, SMTP, model and payment service interoperability is **Not verified in the current repository.** Historical and controlled verification is tracked in the [delivery plan](../milestones/06-delivery-plan.md).
