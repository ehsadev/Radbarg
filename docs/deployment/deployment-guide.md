# Local runtime and configuration

The [Compose file](../../compose.yaml) and [Dockerfile](../../Dockerfile) define the checked-in deployment. This guide covers local development, including explicit account-mode configuration.

```mermaid
flowchart LR
  User[Host client] -->|Loopback port| API
  subgraph Compose[Local Compose project]
    PG[(PostgreSQL 17)] -->|Healthy| Migration[Alembic migration job]
    Migration -->|Completed| API[Uvicorn API]
    Migration -->|Completed| Worker[Ingestion worker]
    Q[(Qdrant 1.14.1)] -->|Healthy| API
    Q -->|Healthy| Worker
    API -->|SQL| PG
    Worker -->|SQL| PG
    API -->|Search| Q
    Worker -->|Index| Q
    API --> PDFs[(Shared document volume)]
    Worker --> PDFs
    API --> Cache[(Shared model cache)]
    Worker --> Cache
  end
```

Named volumes also persist PostgreSQL and Qdrant data. The worker creates the configured 384-dimensional E5 collection if absent. Keep API and worker on the same database, file root, collection and embedding model. The image installs English and Persian Tesseract data.

```sh
docker compose up --build
```

The default host endpoint is `http://127.0.0.1:8000`. To run outside containers with PostgreSQL and Qdrant available, run the migration once, then start the last two commands in separate terminals with the required environment.

```sh
uv run --locked alembic upgrade head
uv run --locked uvicorn api.server:create_app --factory --host 127.0.0.1 --port 8000
uv run --locked radbarg-worker
```

## Configuration

[Example environment](../../.env.example) lists starter settings. CLI and demo load dotenv; the persistent processes read their environment. Compose reads substitution values and passes only settings listed in its service definitions.

| Scope | Settings |
| --- | --- |
| Database and files | `RADBARG_DATABASE_URL` (SQLAlchemy `postgresql+psycopg://` URL), `RADBARG_FILE_ROOT`, `RADBARG_LOCAL_OWNER_ID` for local API mode |
| Vector store and cache | `RADBARG_QDRANT_URL`, `RADBARG_QDRANT_COLLECTION`, optional `RADBARG_QDRANT_API_KEY`, `HF_HUB_CACHE`, `HF_HUB_OFFLINE` (requires populated cache) |
| Worker controls | `RADBARG_WORKER_POLL_SECONDS` (2), `RADBARG_OCR_ENABLED` (enabled), `RADBARG_TESSERACT_COMMAND`, `RADBARG_OCR_TIMEOUT_SECONDS` (20), `RADBARG_OCR_MAX_OUTPUT_BYTES` |
| CLI/demo/local API generation | `RADBARG_LLM_ENDPOINT`, `RADBARG_LLM_MODEL`, `RADBARG_LLM_API_KEY`, `RADBARG_LLM_TIMEOUT`, `RADBARG_LLM_CONTEXT_BUDGET`, `RADBARG_LLM_MAX_OUTPUT_TOKENS` |
| Demo options | `RADBARG_DEMO_GENERATION_MODELS`, `RADBARG_OPENROUTER_API_KEYS`, `--port`, `--data-dir` |
| Account identity | `RADBARG_API_MODE=accounts`, `RADBARG_PUBLIC_ORIGIN`, `RADBARG_GOOGLE_CLIENT_ID`, `RADBARG_GOOGLE_CLIENT_SECRET`, `RADBARG_SMTP_HOST`, `RADBARG_SMTP_PORT` (465), `RADBARG_SMTP_FROM`, `RADBARG_SMTP_USERNAME`, `RADBARG_SMTP_PASSWORD` |
| Optional account features | `RADBARG_ADMIN_ACCOUNT_IDS` for administration. Both `RADBARG_PROVIDER_ALLOWED_ORIGINS` and `RADBARG_PROVIDER_FERNET_KEYS` for settings. `RADBARG_HOSTED_MODEL_ID`, `RADBARG_HOSTED_ENDPOINT`, `RADBARG_HOSTED_UPSTREAM_MODEL`, `RADBARG_HOSTED_API_KEY` for hosted answers |

In account mode, use a bare HTTPS `RADBARG_PUBLIC_ORIGIN`, register its `/auth/google/callback` redirect, and provide TLS through an HTTPS reverse proxy. Pass account settings to the API process, for example through a local Compose override; the checked-in Compose file starts in local mode. Set the worker to accounts mode too for page quotas. Account uploads need a file-byte entitlement and hosted answers require model access and answer quota. See [server factory](../../src/api/server.py), [worker entry point](../../src/ingestion/runner.py) and [M6 delivery plan](../milestones/06-delivery-plan.md) for controlled setup. Public deployment is **Not verified in the current repository.**
