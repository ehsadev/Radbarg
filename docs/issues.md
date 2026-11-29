# Bugs, blockers and pending checks

Use this log when a finding needs follow-up, changes an implementation decision, or explains a failed check. Link the entry from its milestone. Record the symptom, scope, resolution or next action, and evidence. An unrun check stays pending until there is a result.

## Open

### RB-020 · Account UI cannot open the original PDF source

- **Milestone:** [M7](milestones/07-account-frontend.md)
- **Type and status:** Missing browser API capability, open.
- **Observation:** The account conversation API returns the original document ID, one-based physical page, excerpt, provenance and availability. It does not expose an authenticated PDF view/download route. The account workspace can show the trusted citation metadata but cannot open the source PDF at the cited page.
- **Next action:** Design an owner-scoped PDF response route with safe content disposition, range/size behavior and a viewer page-fragment convention. Test that one account cannot fetch another account's file before adding citation links.

### RB-017 · OCR quality and multi-user product decisions

- **Milestone:** [M6](milestones/06-accounts-ocr-subscriptions.md)
- **Type and status:** Product and quality validation, open.
- **Observation:** Tesseract 5.3.0 matched three of three English and one of three Persian evidence excerpts in both clean and JPEG-degraded synthetic profiles. Page numbers and provenance were preserved. No representative scan corpus or production mail, payment, currency and quota configuration has been selected.
- **Next action:** Evaluate OCR on labeled representative scans. Configure and verify browser sign-in, mail delivery and billing adapters before enabling multi-user or paid access.

### RB-018 · Alembic revision identifier length

- **Milestone:** [M4](milestones/04-api-persistence.md)
- **Type and status:** Migration defect, resolved 2026-11-21.
- **Observation:** The first PostgreSQL upgrade to migration 0006 failed because its revision identifier exceeded Alembic's 32-character version column. This left `ready_index_revision` unapplied and caused integration failures.
- **Correction and verification:** Shortened the revision identifier to `0006_index_backoff`, applied the full chain to disposable PostgreSQL 17, and passed all four integration cases.

### RB-014 · Cross-language cases had same-language duplicates

- **Milestone:** [M3](milestones/03-evaluation.md)
- **Type and status:** Evaluation label flaw, resolved 2026-11-21.
- **Observation:** The first M3 comparison corpus paired translated facts in both PDFs. A diagnostic 52-case v2 retrieval run often retrieved a same-language duplicate on the gold page, while the cross-language case label required the opposite-language copy. This confounded the cross-language retrieval slice; v2 results are excluded from reports.
- **Correction and verification:** Version v3 uses language-exclusive comparison facts and cross-language questions whose evidence occurs only in the opposite-language PDF. The validator now enforces that evidence language differs from question language. `radbarg evaluate validate data/m3` passed for all 101 cases; the 52-case v3 baseline was manually inspected and misses were no longer caused by same-language duplicates. Cross-language recall is still low (1/26), with Persian PDF glyph extraction as a separate known limitation tracked in RB-005.

### RB-013 · Repository-wide Ruff checks include vendored skill

- **Milestone:** [M3](milestones/03-evaluation.md)
- **Type and status:** Existing maintenance issue, open; does not block scoped project checks.
- **Observation:** `uv run --locked --offline ruff check .` and `ruff format --check .` report lint and formatting findings in the copied optional skill under `.codex/skills/ui-ux-pro-max`. The application sources, tests and M3 dataset builder pass scoped Ruff and format checks.
- **Next action:** Decide whether to exclude vendored skill scripts in Ruff configuration or maintain them under the project formatter before relying on repository-wide Ruff commands.

### RB-011 · OpenRouter endpoint and authorization diagnostics

- **Milestone:** [M2](milestones/02-grounded-answers.md)
- **Type and status:** Configuration issue under investigation.
- **Observation:** The maintainer's `.env` sets `RADBARG_LLM_ENDPOINT=https://openrouter.ai/api/v1`, but the HTTP adapter POSTs directly to the configured endpoint. Chat Completions requests require the `/chat/completions` route. The provider returned HTTP 401 during a manual run; the secret value was not inspected or recorded.
- **Correction and next check:** Use `https://openrouter.ai/api/v1/chat/completions` in `.env`. `DEBUG=true` reports the model, prompt size and HTTP status. If 401 persists, verify the configured key and its account permissions with the provider.
- **2026-11-23 verification:** Removed upstream error bodies and endpoint URLs from debug logs after review. A controlled 401 check supplied a private body, reason, prompt, API key and endpoint query token and verified that the logs disclosed only safe metadata.

### RB-012 · CLI did not load dotenv configuration

- **Milestone:** [M2](milestones/02-grounded-answers.md)
- **Type and status:** Usability issue, resolved 2026-11-21.
- **Observation:** `.env` was documented as a manual configuration example, but the CLI read only process environment variables. Hugging Face cache/offline variables therefore had to be set manually for each PowerShell session.
- **Correction and verification:** Added `python-dotenv` as a runtime dependency, load the project-root `.env` before model/provider initialization, and added `HF_HUB_CACHE` and `HF_HUB_OFFLINE` to `.env.example`. The relative project cache example is resolved to an absolute project path. Lockfile updated. Verified dotenv loading and cache resolution without making a provider request; Ruff, formatting, mypy, and all 27 offline tests passed.

### RB-004 · First GitHub Actions run

- **Milestone:** [M0](milestones/00-scaffold.md)
- **Type and status:** Pending remote verification.
- **Observation:** The workflow YAML was parsed and its commands were checked locally on Windows. The hosted Windows and Linux jobs have no recorded run.
- **Next action:** When the repository is published and Actions runs, record the run link and both job results here.

### RB-005 · Persian PDF font mappings and mixed-script reading order

- **Milestone:** [M1](milestones/01-pdf-retrieval.md)
- **Type and status:** Open extraction limitation outside the verified corpus.
- **Observation:** An early synthetic PDF displayed a Persian word correctly but
  returned an incorrect Unicode character. A Chrome-printed variant extracted
  Latin words and numerals in the wrong order within some Persian lines.
- **Corpus correction and check:** Selected a working export and verified its
  rendered pages and normalized evidence. Page 1 retains the order of the
  sentence containing `Saba`. The baseline preserves PyMuPDF output as the raw
  excerpt, so reading order and glyph mapping depend on the PDF.
- **Next action:** Add representative exports and examine raw extraction for
  affected pages before choosing a repair strategy.

### RB-009 · Generation budget counts a different prompt

- **Milestone:** [M2](milestones/02-grounded-answers.md)
- **Type and status:** Acceptance bug, resolved 2026-11-21.
- **Observation:** The E5 passage tokenizer did not count the system instruction and JSON request sent to the generation provider.
- **Correction and verification:** The context selector counts the exact system instruction and serialized user content through a provider-supplied prompt counter. The default uses a conservative UTF-8 byte bound plus 40 framing tokens and reserves 512 tokens for completion. Offline tests cover exact messages, multibyte Persian text, long questions and reservation; the 26-test suite passed. Provider-specific hidden framing and tokenization remain unknown.
- **Follow-up:** Public CLI interoperability is tracked separately in RB-010.

### RB-010 · Local HTTP provider smoke run could not connect

- **Milestone:** [M2](milestones/02-grounded-answers.md)
- **Type and status:** Local CLI interoperability check, resolved 2026-11-21.
- **Observation:** The environment had active HTTP and SOCKS proxy variables. Clearing proxy variables for the smoke process avoided the missing `socksio` issue, but this machine's sandbox still blocked direct Hugging Face access and loopback HTTP.
- **Resolution and verification:** Used the existing pinned E5 artifacts with `HF_HUB_CACHE=data/local/huggingface/hub` and `HF_HUB_OFFLINE=1`, cleared proxy variables only for the test process, then ran the public `radbarg search --answer` CLI against an ephemeral OpenAI-compatible HTTP stub with network-enabled execution. Both requests reached the local stub with the expected `model`, system/user message roles and serialized passage payload. The answerable case returned a Persian answer with a resolved `fa-observatory.pdf` page 1 citation and exit code 0; the unanswerable case returned the explicit insufficient-evidence response and exit code 0. Two HTTP requests were observed. No external provider or credentials were used.

## Resolved

### RB-019 · Concurrent identity sign-in returned an invalid result

- **Milestone:** [M6](milestones/06-accounts-ocr-subscriptions.md#activity-and-review)
- **Resolution:** Read the winning account ID and creation timestamp from a full SQL result row after the competing insert. The previous scalar read returned only the UUID.
- **Verification:** Two parallel sign-ins against PostgreSQL 17 returned the same ID. A repeat sign-in preserved the original timestamp, and the test found zero orphan candidate accounts.

### RB-016 · PostgreSQL document registration needs integration verification

- **Milestone:** [M4](milestones/04-api-persistence.md)
- **Type and status:** Database verification, resolved 2026-11-21.
- **Observation:** The document adapter inserts a document and its initial ingestion job in one transaction and relies on the owner/digest unique constraint to resolve concurrent uploads.
- **Correction and verification:** Applied Alembic revision `0001_document_catalog` to a disposable PostgreSQL 17 container. Added an opt-in integration case that synchronizes two requests after digest lookup, then verifies both return one document ID, exactly one document and job persist, a fresh catalog read sees `queued`, and only the winning file remains. The 60-test suite passed with `RADBARG_TEST_DATABASE_URL` set to the disposable database; the temporary database was isolated from existing containers.

### RB-015 · Browser demo E5 missed the configured model cache

- **Milestone:** [M4](milestones/04-api-persistence.md).
- **Observation:** E5 worked when Hugging Face settings were present in the process environment. The browser demo failed to find its cached artifacts when settings came from `.env`, because the Hub library had already read its import-time settings.
- **Correction and verification:** Load the Hub client when E5 is first selected. The restarted demo answered the same question first with lexical embeddings (512 dimensions), then with cached E5 (384 dimensions). The model switch created an E5 index and both answers cited the original PDF at page 1.

### RB-007 · Redirecting Persian CLI output fails on Windows

- **Milestone:** [M1](milestones/01-pdf-retrieval.md#review-acceptance)
- **Type and status:** CLI bug, resolved on 2026-11-20.
- **Reproduction:** On Windows with ordinary redirected Python stdout using `cp1256`, run `radbarg extract data/m1/fa-observatory.pdf` in a subprocess with stdout captured and no encoding override. Exit code is 1 and stderr contains `UnicodeEncodeError`. The README's English search question also fails in the same environment when its result contains the Persian page.
- **Location:** [Raw page output](../src/cli/main.py) and ranked excerpt output use the stream encoding.
- **Acceptance:** Run both CLI commands with redirected output and no UTF-8 environment override. Verify exit code zero and the intact Persian text.
- **Resolution and verification:** The CLI reconfigures redirected stdout and
  stderr to UTF-8 at startup. Regression subprocess checks verify UTF-8 Persian
  bytes for `extract` and `search` without `PYTHONIOENCODING`; both commands
  returned exit code zero.

### RB-008 · Duplicate PDF inputs displace other source evidence

- **Milestone:** [M1](milestones/01-pdf-retrieval.md#review-acceptance)
- **Type and status:** Retrieval bug, resolved on 2026-11-20.
- **Reproduction:** Run `mixed-reservation-and-loans` from [the cases](../data/m1/cases.jsonl) with `--top-k 2`, supplying the observatory PDF twice and the library PDF once. Both results cite observatory page 1. With unique inputs, library page 1 is rank 2.
- **Location:** [Candidate construction](../src/retrieval/service.py) embeds and ranks chunks each time the same content is supplied.
- **Acceptance:** Deduplicate before ranking using the existing stable identifiers. Verify one candidate per chunk and both expected source documents in the top two, including when the duplicate content has a different filename.
- **Resolution and verification:** Candidate construction now keeps the first
  document for each stable SHA-256 `document_id` before chunking and embedding.
  The regression test supplies the same ID with two filenames and confirms one
  result for it. The real `mixed-reservation-and-loans` run with the observatory
  PDF supplied twice and library PDF once returns both evidence documents in
  ranks 1 and 2.

### RB-001 · Dependency installation blocked in the sandbox

- **Milestone:** [M0](milestones/00-scaffold.md)
- **Type and status:** Environment issue, resolved on 2026-11-20.
- **Symptom:** `uv sync --python 3.13` could not connect to PyPI inside the restricted sandbox and returned Windows socket error 10013.
- **Resolution and verification:** Synced using approved network access and a workspace-local uv cache. The lockfile was generated and `uv sync --locked` subsequently passed in offline mode using the populated cache.

### RB-002 · Ruff formatting on the initial CLI and tests

- **Milestone:** [M0](milestones/00-scaffold.md)
- **Type and status:** Failed verification, resolved on 2026-11-20.
- **Symptom:** The first format check flagged `src/radbarg/cli.py` and `tests/test_cli.py`.
- **Resolution and verification:** Formatted both files. The repository-wide format check and the two CLI tests then passed.

### RB-003 · Evaluation skill could not be written in standard path

- **Milestone:** [M0](milestones/00-scaffold.md)
- **Type and status:** Environment issue, resolved on 2026-11-20.
- **Symptom:** The sandbox blocked creation of the evaluation skill under `.agents/skills/`.
- **Resolution and verification:** Saved the skill at the repository path with approved access. The official skill validator passed for both skill files.

### RB-006 · Local SOCKS proxy interrupted the first E5 download

- **Milestone:** [M1](milestones/01-pdf-retrieval.md)
- **Type and status:** Local verification environment issue, resolved on 2026-11-20.
- **Symptom:** The Hugging Face client detected an environment SOCKS proxy and
  failed to initialize because optional SOCKS support was missing.
- **Resolution and verification:** Prefetched both pinned public artifacts over a
  direct connection into `data/local/huggingface`. The ONNX file hash matched
  the upstream SHA-256. The retrieval CLI passed using that cache with
  `HF_HUB_OFFLINE=1`.
