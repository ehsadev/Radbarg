# Agent toolkit

Use the tool or skill for the phase that needs it. The starter can be built, tested and inspected locally without service credentials.

## Skills

| Skill | When to use it | Source |
|---|---|---|
| `radbarg-pdf-retrieval` | Extracting or normalizing bilingual PDFs, changing chunking, embeddings or ranking | [Project skill](../.agents/skills/radbarg-pdf-retrieval/SKILL.md) |
| `radbarg-rag-evaluation` | Labeling evidence, measuring RAG quality, comparing runs or reviewing abstention and citations | [Project skill](../.agents/skills/radbarg-rag-evaluation/SKILL.md) |
| `security-best-practices` | Optional Python and FastAPI guidance when reviewing upload handling, credentials or access boundaries | [OpenAI curated skill](https://github.com/openai/skills/tree/main/skills/.curated/security-best-practices) |
| `openai-docs` | Optional documentation workflow if the chosen provider is OpenAI or when verifying Codex configuration | [OpenAI curated skill](https://github.com/openai/skills/tree/main/skills/.curated/openai-docs) |
| `gh-fix-ci` | Optional GitHub Actions troubleshooting once the repository has a remote and an actual failed run | [OpenAI curated skill](https://github.com/openai/skills/tree/main/skills/.curated/gh-fix-ci) |

The project skills live under `.agents/skills/`. For agents without automatic discovery, the root [AGENTS.md](../AGENTS.md) provides direct links to the relevant instructions. Review external skills before adopting them and keep project-specific guidance in the repository. [Codex skill documentation](https://learn.chatgpt.com/docs/build-skills)

## Tooling

| Stage | Tooling | What it gives the agent |
|---|---|---|
| Scaffold | Python 3.13, uv, Ruff, mypy, pytest, GitHub Actions | Locked dependencies and the same quality checks on the developer machine and CI. |
| Retrieval | PyMuPDF, Tokenizers, ONNX Runtime CPU, NumPy, multilingual E5 small | Inspectable extraction and embeddings. Evaluate exact retrieval before adding Qdrant. |
| Answer and evaluation | Configurable LLM adapter, offline pytest cases, versioned evaluation data | Reproducible regression checks and measured provider behavior when real calls are intended. |
| Persistent API | FastAPI/Pydantic, SQLAlchemy/Alembic, PostgreSQL, Qdrant, Docker Compose | HTTP validation, migrations, ownership and a repeatable local integration environment. |

## Primary references

- [AGENTS.md conventions](https://learn.chatgpt.com/docs/agent-configuration/agents-md) and [uv in GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/).
- [PyMuPDF text extraction](https://pymupdf.readthedocs.io/en/latest/recipes-text.html), [PyMuPDF licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) and [multilingual E5 model card](https://huggingface.co/intfloat/multilingual-e5-small).
- [FastAPI testing](https://fastapi.tiangolo.com/tutorial/testing/), [Alembic migrations](https://alembic.sqlalchemy.org/en/latest/tutorial.html) and [Qdrant search filters](https://qdrant.tech/documentation/search/filtering/).
