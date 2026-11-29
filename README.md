# Radbarg | ردبرگ

Bilingual PDF question answering with page citations. Radbarg is a learning project in retrieval-augmented generation (RAG) using Persian and English PDFs.

The browser workspace shows how a PDF becomes a searchable index and how a
question becomes an answer with source pages. The CLI exposes extraction,
retrieval, generation and evaluation separately.

## Architecture

```mermaid
flowchart LR
  Developer[Developer] --> CLI[CLI]
  Browser[Browser] --> Demo[Standalone loopback workspace]
  Browser -->|Same-origin account UI| API[FastAPI]
  CLI --> Core[PDF retrieval and answer logic]
  Demo --> Core
  Demo --> Local[(Local PDFs and model indexes)]
  subgraph Persistent[Persistent runtime]
    API -->|Metadata and jobs| PG[(PostgreSQL)]
    API -->|Original PDFs| Files[(Shared PDF volume)]
    Worker[Ingestion and cleanup worker] -->|Claim jobs| PG
    Files -->|Read PDFs| Worker
    Worker -->|Publish vectors| Q[(Qdrant)]
    API -->|Owner-scoped search| Q
  end
  API --> Core
  Worker --> Core
  Core -->|Optional generation| Provider[Configured model API]
```

Python 3.13 powers the CLI and services. PyMuPDF handles extraction, Tesseract
handles worker OCR, and multilingual E5 runs via ONNX Runtime. FastAPI serves the
persistent API and plain HTML, CSS, and JavaScript for the account interface.
SQLAlchemy and Alembic support PostgreSQL persistence. Qdrant stores the
rebuildable vector index. See the [architecture overview](docs/architecture/overview.md).

## Run the browser demo

![Radbarg workspace with a cited answer and a link to the source page](docs/assets/radbarg-demo.webp)

From a repository checkout with Python 3.13 and uv installed:

```sh
uv sync --locked
uv run --locked python -m demo.server
```

Open the local address printed in the terminal. Pass `--port 8765` to request
a fixed port. Load the sample PDF and ask
`How many books can a library member borrow?`, or upload a text-based PDF of
your own. Open a citation to view the original PDF at its physical page.
Open the saved files section to search an existing PDF. The advanced section
contains the model selectors and previews of extracted text, chunks,
embeddings and retrieved evidence.

The default uses local lexical embeddings and an extractive answer from
retrieved evidence. Choose multilingual E5 for semantic embeddings. Its first
run needs the pinned model files in the local cache or access to download them.
To add generative models, copy `.env.example` to `.env` and set the
OpenAI-compatible endpoint and key. Use `RADBARG_DEMO_GENERATION_MODELS` to
list the provider model IDs you want to offer in the chat. With a configured
provider, selected excerpts and the question are sent to that provider.

Open the advanced section to add OpenRouter keys and enable free models.
Add backup keys through the same form or use the comma-separated
`RADBARG_OPENROUTER_API_KEYS` setting in `.env`. The form stores keys in
server memory until restart. The demo tries another key for HTTP 401, 429,
502, 503 or 504 and prefers the last successful key for later requests.
Online embeddings send PDF text chunks and questions to OpenRouter.
Use both local model choices for confidential files.

The local library and model-specific indexes survive a restart under
`data/local/demo`, which Git ignores. Use `--data-dir` to put them elsewhere.
The demo listens on loopback and is intended for personal use on your machine.
The persistent API worker can OCR image-only pages with the English and Persian
Tesseract language packs. OCR is bounded and preserves physical page numbers;
recognition quality depends on scan quality and still needs evaluation on a
representative Persian corpus.

## Run locally

### Persistent API and ingestion worker

The PostgreSQL API and background worker are a separate multi-user foundation
from the loopback browser demo. Copy `.env.example` to `.env` and configure the
database, owner and Qdrant values. To start PostgreSQL, Qdrant, migrations, the
API and worker together, run:

```sh
docker compose up --build
```

The Compose setup is for local development and includes a development database
password and a fixed local owner. The API is available at `http://127.0.0.1:8000`.
Set `RADBARG_LLM_API_KEY` to
enable generated answers. The first API or worker request downloads the pinned
E5 files unless they are already cached in the persistent model volume.

For the account browser workspace, apply the latest migrations and set
`RADBARG_API_MODE=accounts` in the API environment. The API serves the account UI
on the same origin: `/` redirects to `/app/account/`, and a signed-in user can
open `/app/workspace/`. This workspace uses the account document and conversation
APIs; it is separate from the single-user `demo.server` UI described above.
Configure `RADBARG_PUBLIC_ORIGIN` as the exact HTTPS origin,
`RADBARG_GOOGLE_CLIENT_ID`, `RADBARG_GOOGLE_CLIENT_SECRET`, and the SMTP settings
`RADBARG_SMTP_HOST`, `RADBARG_SMTP_PORT` (default 465), `RADBARG_SMTP_FROM`,
`RADBARG_SMTP_USERNAME`, and `RADBARG_SMTP_PASSWORD` in the API process environment.
Register `<public origin>/auth/google/callback` as the Google redirect URI.
Serve the API behind HTTPS and keep authentication query strings out of proxy
access logs. The Compose API port binds to loopback but does not provide TLS by
itself; configure a local HTTPS reverse proxy for browser account sign-in, with
`RADBARG_PUBLIC_ORIGIN` matching that browser origin. Account-mode generation and
public release requirements are tracked in the [M6 delivery plan](docs/milestones/06-delivery-plan.md).
For credential-free automated verification, use the disposable PostgreSQL test
setup and controlled identity/model adapters in that plan.

Optional account-mode settings include `RADBARG_ADMIN_ACCOUNT_IDS` (comma-separated
UUIDs), `RADBARG_PROVIDER_ALLOWED_ORIGINS` and `RADBARG_PROVIDER_FERNET_KEYS`
(comma-separated HTTPS origins and Fernet keys), and the server-owned hosted model
configuration `RADBARG_HOSTED_MODEL_ID`, `RADBARG_HOSTED_ENDPOINT`,
`RADBARG_HOSTED_UPSTREAM_MODEL` and `RADBARG_HOSTED_API_KEY`. To apply page quotas,
use `RADBARG_API_MODE=accounts` in the worker as well. Local plan fixtures use
`file_bytes`, `pages` and `answers` limits. Saved personal settings have no
outbound transport configured in the server.

For a local Python setup, apply the schema and start the API and worker in
separate terminals after PostgreSQL and Qdrant are available:

```sh
uv run --locked alembic upgrade head
uv run --locked uvicorn api.server:create_app --factory --host 127.0.0.1 --port 8000
uv run --locked radbarg-worker
```

In local API mode, one configured owner is resolved for development. In account
mode, document and conversation ownership comes from the authenticated session;
the browser workspace renders server-returned citation metadata. The worker uses
the pinned multilingual E5 model and creates the configured Qdrant collection
with 384 dimensions if it does not already exist. The vector collection must use
the same embedding model and dimension for every indexed document. Provider
settings and admin controls remain optional; there is no browser checkout or
payment-provider integration.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (0.13.6 or newer), then run these commands from the project root. The project targets Python 3.13.

```sh
uv sync --locked
uv run --locked radbarg extract data/m1/fa-observatory.pdf
uv run --locked radbarg search data/m1/fa-observatory.pdf data/m1/en-library.pdf --query "Which dome houses the observatory's solar camera?" --top-k 3
```

The sample query returns the Persian PDF's page 3 at rank 1. The CLI reports
skipped pages on standard error. The first search downloads about 490 MB of
[multilingual E5 model artifacts](https://huggingface.co/intfloat/multilingual-e5-small).
Inference runs locally on CPU. Set `HF_HUB_OFFLINE=1` to search using an existing
Hugging Face cache. The [M1 corpus](data/m1/README.md) includes both sample PDFs
and their evidence labels.

## Retrieval evaluation

The frozen `m3-v3` comparison set contains 52 Persian and English retrieval
cases. The recorded E5 small baseline uses 256-token chunks, 24-word overlap,
exact cosine ranking and top 5. It retrieved required evidence for 27/52 cases
(Recall@5 0.519); English was 14/26 (0.538), Persian 13/26 (0.500), and
cross-language retrieval 1/26 (0.038). Direct lookup was 26/26. The measured
query latency was p50 2.03 s and p95 2.82 s on Windows 11. A 128-token run had
the same overall recall (0.519) and higher latency (p50 2.66 s, p95 2.98 s).
These are retrieval-only runs: generation, answer correctness and citation
support were not evaluated. Cross-language retrieval remains a known weakness.
See the raw [baseline predictions](reports/m3-v3/baseline.jsonl),
[baseline report](reports/m3-v3/baseline-report.json) and
[128-token comparison](reports/m3-v3/chunk-128-report.json).

## Code layout

All application code lives under the single `src/` source root. Packages are
named after their capabilities; the project name is not repeated in every
folder. Application services stay with the capability they implement instead
of collecting in a global `services/` directory.

```text
src/
├── documents/   # document contracts, service, HTTP routes and storage adapters
├── ingestion/   # PDF extraction, chunking and embeddings
├── retrieval/   # passage search and ranking
├── answers/     # answer context, validation and citation resolution
├── providers/   # external model API adapters
├── evaluation/  # datasets, benchmark runs and scoring
├── demo/        # local browser demo and static files
├── api/         # FastAPI app composition and dependency wiring
└── cli/         # command-line interface
```

The API and CLI are entry points. They call capability services; database,
file storage and model-provider details stay in adapters. The installed
command remains `radbarg` even though its Python package is `cli`.

### Generate a grounded answer

Copy `.env.example` to `.env`, edit the endpoint, model and API key for your
OpenAI-compatible provider, then run an answer query. The CLI loads `.env`
automatically at startup, including the local Hugging Face cache settings:

```powershell
Copy-Item .env.example .env
# Edit .env and replace the provider endpoint, model and API key.
uv run --locked radbarg search data/m1/fa-observatory.pdf --query "بازدید عمومی چه زمانی شروع می‌شود؟" --answer
```

The sample values target OpenAI; substitute settings from your provider. For
OpenRouter, use an endpoint ending in `/api/v1/chat/completions` and a model ID
enabled for your account. Set `$env:DEBUG = "true"` before running to log the
model, prompt size and provider HTTP status. `.env` is ignored by Git and should
contain your private API key.
The first run also needs the local E5 model artifacts described above.

## Verify a change

```sh
uv run --locked radbarg evaluate validate data/m3
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
```

See the [contribution guide](docs/development/contribution-guide.md) for how to
extend a capability and record verification. Use new output paths when running
an [evaluation comparison](docs/evaluation.md).

## Security

Local API mode uses one configured development owner. Account mode derives
ownership from a persisted session and checks browser origin for cookie-authenticated
writes. Keep credentials in private environment settings. Configured model
providers receive the data described in the [security model](docs/security/security-model.md).

## License

No license file is present in the repository.

## Project documentation

- [Project status, progress and next action](docs/roadmap.md)
- [Documentation index and tracking workflow](docs/README.md)
- [Architecture and data contracts](docs/architecture.md)
- [Complete module inventory](docs/architecture/module-map.md)
- [HTTP API reference](docs/api/api-reference.md)
- [Deployment and environment configuration](docs/deployment/deployment-guide.md)
- [Processing workflows and request sequences](docs/workflows/main-workflows.md)
- [Persistence model](docs/database/schema.md)
- [Evaluation protocol](docs/evaluation.md)
- [Agent tools, skills, and primary references](docs/agent-toolkit.md)
- [Coding agent instructions](AGENTS.md)
