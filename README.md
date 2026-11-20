# Radbarg | ردبرگ

Bilingual PDF question answering with page citations. Radbarg is a learning project in retrieval-augmented generation (RAG) using Persian and English PDFs.

The CLI extracts raw PDF text and ranks excerpts from local Persian and English
PDFs. Each result includes the source file and one-based physical page number.

## Run locally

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
request endpoint/model and provider error body (up to 8 KB); logs never include
the API key. `.env` is ignored by Git and should contain your private API key.
The first run also needs the local E5 model artifacts described above.

## Verify a change

```sh
uv run --locked radbarg evaluate validate data/m3
uv run --locked radbarg evaluate retrieve data/m3 --split comparison --output reports/m3-v3/baseline.jsonl --config-output reports/m3-v3/baseline-config.json
uv run --locked radbarg evaluate score data/m3 reports/m3-v3/baseline.jsonl --split comparison --output reports/m3-v3/baseline-report.json
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
```

## Project documentation

- [Project status, progress and next action](docs/roadmap.md)
- [Documentation index and tracking workflow](docs/README.md)
- [Architecture and data contracts](docs/architecture.md)
- [Evaluation protocol](docs/evaluation.md)
- [Agent tools, skills, and primary references](docs/agent-toolkit.md)
- [Coding agent instructions](AGENTS.md)
