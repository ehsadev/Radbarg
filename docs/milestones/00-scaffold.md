# M0 · Project scaffold

**Status:** Complete. Local acceptance verified on 2026-11-20.

**Goal:** Establish a runnable Python project and a development workflow that a maintainer and a coding agent can pick up from the repository.

## Requirements and execution

| Step | Requirement and input | Actual output | Acceptance check |
|---|---|---|---|
| 00.1 | Initialize the empty Radbarg workspace and choose the project toolchain. | Local Git repository on `main`, Python 3.13 config, [package settings](../../pyproject.toml) and [lockfile](../../uv.lock). | `git status` identifies `main`. Locked dependency sync succeeds. |
| 00.2 | Add the Python package and a runnable command. | [CLI](../../src/radbarg/cli.py), module entry point and [tests](../../tests/test_cli.py). | CLI prints help and reports its installed version. Test suite passes. |
| 00.3 | Turn the product brief into a repository guide and scoped agent workflows. | [Architecture](../architecture.md), [evaluation protocol](../evaluation.md), [AGENTS.md](../../AGENTS.md) and [two project skills](../agent-toolkit.md#skills). | Both skills pass validation. Internal Markdown links resolve. |
| 00.4 | Configure repeatable verification for development and CI. | Ruff, mypy, pytest and a [GitHub Actions workflow](../../.github/workflows/ci.yml) targeting Windows and Linux. | Local checks pass and the workflow YAML parses. Hosted verification is tracked in [RB-004](../issues.md#rb-004--first-github-actions-run). |

- [x] 00.1 Initialize and lock the project.
- [x] 00.2 Verify the CLI through its entry points.
- [x] 00.3 Validate docs and skills.
- [x] 00.4 Verify local quality commands and CI configuration.

## Verification record

| Procedure | Environment | Observed result |
|---|---|---|
| `uv sync --locked` | Windows, Python 3.13.16, populated uv cache | Passed offline. |
| `uv run --locked ruff check .` and `uv run --locked ruff format --check .` | Windows | Passed after formatting two files. [RB-002](../issues.md#rb-002--ruff-formatting-on-the-initial-cli-and-tests) |
| `uv run --locked mypy` | Windows | Passed for four source and test files. |
| `uv run --locked pytest` | Windows | Two tests passed. |
| `uv run --locked radbarg --version` and `uv run --locked python -m radbarg --help` | Windows | Reported `radbarg 0.1.0` and displayed usage. |
| `uv build --out-dir dist` | Windows | Built a wheel and source archive. The source archive contained no uv cache, virtual environment or Git metadata. |
| Skill validator, Markdown link check and YAML parse | Windows | Two valid skill files, eight Markdown files checked at scaffold delivery, and valid workflow YAML. |

## Activity and review

- **2026-11-20 · Scaffold delivery.** Chose a Windows-verified Python 3.13 CLI baseline. Resolved the [dependency access issue](../issues.md#rb-001--dependency-installation-blocked-in-the-sandbox), [format check failure](../issues.md#rb-002--ruff-formatting-on-the-initial-cli-and-tests) and [skill write restriction](../issues.md#rb-003--evaluation-skill-could-not-be-written-in-standard-path). The current CLI supports help and version. PDF processing starts in [M1](01-pdf-retrieval.md).
- **2026-11-20 · Documentation review.** Added a dashboard, six ordered milestone records and a shared issue log. Added the tracking workflow to the coding-agent instructions. Verified relative links and heading anchors across 16 Markdown files and matched all six dashboard rows to their milestone checklists. Locked sync, Ruff, mypy and both CLI tests also passed.
