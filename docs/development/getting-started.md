# Developer setup

Use Python 3.13 and uv 0.13.6 or newer from a repository checkout. The [project configuration](../../pyproject.toml) declares package entry points and test tooling.

```sh
uv sync --locked
uv run --locked radbarg --version
uv run --locked radbarg extract data/m1/fa-observatory.pdf
uv run --locked python -m demo.server
```

Open the printed loopback address. Load the sample PDF and ask “How many books can a library member borrow?” The demo uses lexical embeddings and evidence extraction by default. Its library persists under `data/local/demo`; the citation opens the original PDF at the corresponding physical page. Use the [runtime guide](../deployment/deployment-guide.md) for persistent API, worker and credential configuration.

```sh
uv run --locked radbarg search data/m1/fa-observatory.pdf data/m1/en-library.pdf --query "Which dome houses the observatory's solar camera?" --top-k 3
uv run --locked radbarg evaluate validate data/m3
```

Search uses pinned multilingual E5 model artifacts and may download them on first run. Set `HF_HUB_OFFLINE=1` with a populated model cache for offline inference. For `search --answer`, copy the example environment file to `.env` and provide a compatible model endpoint, model ID and private key. See the [evaluation protocol](../evaluation.md) for running a comparison without overwriting historical results.

## Verify changes

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
```

[CI](../../.github/workflows/ci.yml) configures these checks plus CLI version on Windows and Ubuntu. Default tests use controlled boundaries without model downloads, paid APIs or credentials. PostgreSQL integration tests skip without `RADBARG_TEST_DATABASE_URL`; use the disposable schema procedure in the [M6 delivery plan](../milestones/06-delivery-plan.md). Remote CI execution is tracked in the [issue log](../issues.md#rb-004--first-github-actions-run).

See [contributing](contribution-guide.md) and the [module inventory](../architecture/module-map.md).
