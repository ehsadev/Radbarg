# Working on Radbarg

Radbarg is a Persian/English PDF RAG project built as a learning exercise. Start at the [project dashboard](docs/roadmap.md) and read the linked milestone before working on it. Read [the architecture](docs/architecture.md) for data contracts and [the evaluation protocol](docs/evaluation.md) for changes to retrieval or answers.

## Development workflow

- Explain the concept and proposed behavior in a few sentences before a substantial implementation. Give the maintainer room to implement or review the part that teaches the concept. Confirm with the maintainer before moving to the next major milestone.
- Keep the CLI and, later, API thin. Implement extraction, retrieval, citation resolution, and evaluation as testable Python code. Add an abstraction when it has an actual boundary or caller.
- Preserve the original document ID, one-based physical PDF page and source excerpt end to end. PDF contents are untrusted input. Use server-side metadata to resolve citations.
- Tests for changes in the default suite run offline without model downloads, paid APIs, or credentials. Use a controlled substitute at those boundaries and test real integrations separately.
- Before starting implementation, identify the next unchecked step in its milestone file and record any new requirements, inputs, expected outputs and planned verification. Keep the sequence current when priorities change.
- Before handing off, update the milestone with completed steps, actual outputs, executed checks and results, review findings, and the next unfinished step. Record meaningful changes in a dated activity entry. Mark unrun checks as pending or skipped with a reason.
- Record bugs, blockers and important limitations in [the issue log](docs/issues.md) and link them from the affected milestone. For resolved issues, record the correction and the check that verified it. Update the dashboard when progress or the next action changes.
- Update architecture or evaluation documentation when a contract changes. Benchmarks require actual runs with a recorded configuration. [Tracking workflow](docs/README.md#how-to-record-work)

## Skills and verification

- Use [radbarg-pdf-retrieval](.agents/skills/radbarg-pdf-retrieval/SKILL.md) when changing extraction, normalization, chunking, embeddings or ranking.
- Use [radbarg-rag-evaluation](.agents/skills/radbarg-rag-evaluation/SKILL.md) for benchmark cases, comparisons, citations or abstention evaluation.
- See [the toolkit](docs/agent-toolkit.md) for optional skills, tooling and upstream references.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
```

## Codex multi-agent coordination

Use the project-scoped roles and workflow in [.codex/README.md](.codex/README.md) when delegating. The orchestrator verifies agent reports against actual files and executed checks. Give concurrent writers separate files, preserve unrelated user work, and never commit or push without explicit authorization. Subagent role instructions do not override the parent session's sandbox.
