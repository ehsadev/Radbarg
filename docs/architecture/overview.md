# System architecture

Radbarg is a Persian and English PDF RAG learning project. It preserves physical PDF page provenance from extraction through retrieval and answer citation. The persistent application is a modular monolith with separate API and worker processes. The CLI and standalone demo are independent entry points over shared processing code.

```mermaid
flowchart LR
  Dev[Developer] --> CLI[CLI]
  User[Browser user] --> Demo[Loopback demo and static UI]
  User --> Web[Same-origin account UI]
  Client[API client] --> API[FastAPI]
  Web -->|HTTP and session cookie| API
  subgraph Local[Standalone execution]
    CLI --> Core[PDF processing and RAG]
    Demo --> Core
    Demo --> Store[(Local library and indexes)]
  end
  subgraph Persistent[Persistent application]
    API -->|SQL| PG[(PostgreSQL)]
    API -->|Store originals| Disk[(PDF volume)]
    PG -->|Leased jobs| Worker[Ingestion and cleanup worker]
    Disk -->|PDF bytes| Worker
    Worker -->|Vector updates| Q[(Qdrant)]
    API -->|Scoped vector search| Q
  end
  subgraph External[Optional external boundaries]
    Google[Google OIDC]
    Mail[SMTP]
    Models[Model API]
  end
  API <-->|OIDC| Google
  API -->|Sign-in links| Mail
  API -->|Question and excerpts| Models
  Core -->|Configured generation| Models
  Demo -->|Configured online embeddings| Models
```

| Surface | Entry point | State and status |
| --- | --- | --- |
| CLI | [cli.main:main](../../src/cli/main.py) | Implemented. Command-scoped in-memory retrieval and explicit evaluation output files. |
| Standalone demo | [python -m demo.server](../../src/demo/server.py) | Implemented. Local PDF/index persistence and in-memory job progress; lexical embeddings and extractive answers by default. |
| Persistent API | [api.server:create_app](../../src/api/server.py) | Implemented. Development owner by default; account mode uses persisted sessions. |
| Account frontend | [api.frontend](../../src/api/frontend.py) and [browser assets](../../src/demo/static) | Implemented sign-in and workspace code. Full browser acceptance pending in [M7](../milestones/07-account-frontend.md). |
| Persistent worker | [ingestion.runner:main](../../src/ingestion/runner.py) | Implemented PostgreSQL job polling, OCR, indexing and cleanup. |
| Commerce and personal models | [billing](../../src/billing), [providers](../../src/providers) | Partially implemented. Provider-neutral billing and encrypted settings exist. Live checkout and personal outbound transport are missing from server composition. |

**Planned** work lives in the [dashboard and milestones](../roadmap.md). **Deprecated** public interfaces were not identified in the inspected application. Production deployment and live provider interoperability are **Not verified in the current repository.**

See the [module inventory](module-map.md), [contract reference](../architecture.md), [runtime guide](../deployment/deployment-guide.md), and [integration inventory](integrations.md).
