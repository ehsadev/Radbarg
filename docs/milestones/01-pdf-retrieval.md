# M1 · PDF extraction and retrieval

**Status:** Complete. Independently verified on 2026-11-20.  
**Depends on:** [M0](00-scaffold.md).

**Goal:** Show ranked excerpts from local Persian and English text PDFs with an accurate physical page number for each result.

## Requirements

- Use the local CLI and at least one shareable PDF per language. Make raw extraction inspectable and preserve page numbers when pages are skipped.
- Keep search normalization separate from the visible excerpt where they differ. Keep chunks page-local and within the embedding token budget.
- Retrieve across several documents with multilingual E5 and exact cosine similarity. Distinguish corrupt, encrypted, empty and OCR-required input outcomes.

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 01.1 | A Persian and an English text PDF with distribution terms. | Corpus references and labeled questions with document, physical page and excerpt. | Open each labeled page in the PDF and verify its excerpt. Confirm redistribution terms before committing files. |
| 01.2 | The labeled PDFs and synthetic blank, encrypted, image-only and invalid cases. | Extracted pages with raw text and distinct outcomes for unsupported inputs. | Compare Persian and English extraction with the source. Verify that skipping an empty page preserves the number of subsequent pages. |
| 01.3 | Extracted pages, Unicode cases and the embedding tokenizer. | Normalized search text and page-local chunks that still trace to their excerpts. | Check mixed script, half-spaces, source text and hard token limits, including prefixes and special tokens. |
| 01.4 | Chunk texts, queries, controlled vectors and the E5 model. | Embedding adapter and ranked results with document and page metadata. | Check rank order with deterministic vectors. Compare actual E5 results with labeled evidence in both languages. |
| 01.5 | Indexed documents and labeled questions. | CLI output with rank, file, page and excerpt. | Run the CLI end to end across two PDFs and inspect observed ranks and page numbers. |

Use original synthetic text for the first corpus, with a deliberately blank middle
page and Persian mixed-script text. Record distribution terms, PDF hashes and
page-level evidence under `data/m1/`. Review rendered pages and compare their
wording with the labels before using the corpus for extraction checks. Run unit
tests offline and verify the public E5 model separately on the labeled samples.

Use SHA-256 of the PDF bytes as the local document ID. Use Unicode normalization
for search while retaining the raw extracted text and its character offsets.
Start with a 256-token passage budget including the E5 prefix and special tokens,
and overlap of up to 24 source words. Verify the budget with a controlled
tokenizer in the default suite and the real tokenizer in a separate smoke run.

Use the upstream multilingual E5 small CPU ONNX graph at a fixed revision, with
the tokenizer from the same revision. Verify role prefixes, masked mean pooling
and exact cosine ranking. For each answerable sample query, record the rank of
every labeled excerpt and its physical page number from the CLI.

- [x] 01.1 Select PDFs and label expected evidence.
- [x] 01.2 Implement and verify page extraction.
- [x] 01.3 Implement and verify normalization and chunking.
- [x] 01.4 Implement and verify embeddings and ranking.
- [x] 01.5 Verify retrieval through the CLI, including redirected Persian output and duplicate inputs.

## Verification results

- Ran `uv sync --locked --offline`, `uv run --locked --offline ruff check .`,
  `uv run --locked --offline ruff format --check .`,
  `uv run --locked --offline mypy` and `uv run --locked --offline pytest` on
  Windows with Python 3.13.16. All checks and 13 tests passed.
- Ran all five answerable `m1-v1` cases through the `search` CLI on both PDFs
  with `--top-k 3`. Configuration used PyMuPDF 1.28.2, ONNX Runtime 1.32.0 CPU,
  multilingual E5 small revision `ccc66d3bcd826f577e26b9a4072cc5fe3a7ad6a3`,
  the 256-token passage budget and up to 24 words of overlap. The source was
  the local M1 working tree before the initial Git commit.
- Counted a hit when the file and physical page matched and the normalized
  excerpt contained the normalized label. The two cases for abstention and
  clarification are pending a grounded-answer implementation. Only four
  passages were indexed, so the results verify pipeline behavior on the sample
  corpus.
- The actual tokenizer split a long mixed-script passage into inputs of 256,
  256, 256 and 49 tokens, counting the passage prefix and special tokens. The
  adapter rejected a query above 512 tokens.

| Case | Query → evidence language | Verified evidence | Rank | Cosine score |
|---|---|---|---:|---:|
| `fa-visit` | fa → fa | Observatory, physical page 1 | 1 | 0.9235 |
| `en-loan-limit` | en → en | Library, physical page 1 | 1 | 0.8785 |
| `en-solar-camera` | en → fa | Observatory, physical page 3 | 1 | 0.7455 |
| `fa-return-box` | fa → en | Library, physical page 2 | 1 | 0.8092 |
| `mixed-reservation-and-loans` | mixed → fa | Observatory, physical page 1 | 1 | 0.8352 |
| `mixed-reservation-and-loans` | mixed → en | Library, physical page 1 | 2 | 0.8335 |

All six evidence units were found within the top three. The README contains the
reproduction command. The local run record at
`reports/local/m1-retrieval-run.json` includes raw CLI outputs and timings.

## Independent verification

- Locked offline sync, Ruff lint and format checks, and mypy passed on Windows. All 13 pytest tests passed.
- Re-ran all five answerable cases through the installed CLI using the pinned ONNX model, cached artifacts and UTF-8 subprocess output. Four cases retrieved their expected evidence at rank 1. The mixed case found its two expected excerpts at ranks 1 and 2. All six evidence units matched the labeled file, physical page and normalized excerpt.
- The real E5 tokenizer produced passage lengths of 256, 256, 256, 256 and 143 for a long mixed-script input. Every excerpt matched its original offsets and retained page 3. The encoder rejected a query above 512 tokens.
- Reviewed the rendered first Persian page and checked both Persian evidence labels, including the sentence with `Saba`. Raw CLI outputs and timings are in `reports/local/m1-independent-review.json`.

## Review acceptance

1. Resolve [RB-007](../issues.md#rb-007--redirecting-persian-cli-output-fails-on-windows). Verify that redirected `extract` and `search` exit successfully and preserve the Persian text without a caller environment override.
2. Resolve [RB-008](../issues.md#rb-008--duplicate-pdf-inputs-displace-other-source-evidence). Verify that running the mixed question with the same Persian PDF twice still returns both labeled source documents at `--top-k 2`.
3. Rerun the offline suite and the five answerable CLI cases. Close step 01.5 when the checks pass.

## Review acceptance results · 2026-11-20

- Resolved [RB-007](../issues.md#rb-007--redirecting-persian-cli-output-fails-on-windows).
  Redirected `extract` and `search` subprocess regression checks returned zero
  and preserved Persian as UTF-8 bytes without `PYTHONIOENCODING`.
- Resolved [RB-008](../issues.md#rb-008--duplicate-pdf-inputs-displace-other-source-evidence).
  Duplicate content under a second filename is collapsed by SHA-256 document
  ID before chunking. The mixed case with the observatory PDF supplied twice
  returned Observatory page 1 and Library page 1 at ranks 1 and 2.
- `uv run --locked --offline ruff check .`, `ruff format --check .`, `mypy` and
  `pytest` passed; pytest reported 16 passed. The cache was directed to the
  workspace because the default user cache was not writable in the sandbox.
- All five answerable `m1-v1` cases were rerun with the pinned multilingual E5
  small ONNX CPU model, cached artifacts, both PDFs and `top-k=3`. All six
  labeled evidence units were present in the results, and both multi-document
  units were ranks 1 and 2. Raw output and timings are recorded in
  `reports/local/m1-review-acceptance.json`.
- Remaining limitation: extraction quality and mixed-script reading order
  depend on PDF font mappings and layout; see [RB-005](../issues.md#rb-005--persian-pdf-font-mappings-and-mixed-script-reading-order).
  This small synthetic corpus is a smoke test, not a broad retrieval benchmark.
- **Next step:** Maintainer review of M1. M2 remains planned and has not started.

## Activity and review

- **2026-11-20 · Plan recorded.** The first review is the sample PDFs and their labeled page excerpts. Implementation, test results and outputs are pending.
- **2026-11-20 · Corpus and extraction.** [Two synthetic PDFs and seven labeled
  cases](../../data/m1/README.md) are available. Rendered all five physical pages
  with Poppler and compared their wording with the evidence. The Persian sample
  preserves the order of the mixed-script sentence in raw extraction and skips
  page 2. The [extraction tests](../../tests/test_pdf.py) passed for usable,
  invalid, missing, password-protected, blank, image-only and partially
  extractable files.
- **2026-11-20 · Normalization and chunking.** Added [page-local
  chunking](../../src/ingestion/chunks.py) with stable IDs and raw character
  offsets. All 10 offline tests passed, including Unicode normalization, source
  offsets, overlap, long words and matching every labeled excerpt to its page
  after normalization. Full-model verification is pending.
- **2026-11-20 · Retrieval and CLI verified.** Added the local
  [embedding adapter](../../src/ingestion/embeddings.py),
  [ranking](../../src/retrieval/service.py) and
  [CLI commands](../../src/cli/main.py). The controlled-vector test verified
  cosine ordering and source metadata. The real-model run verified all five
  answerable cases. Recorded the
  [Persian extraction limitation](../issues.md#rb-005--persian-pdf-font-mappings-and-mixed-script-reading-order)
  and the [download workaround](../issues.md#rb-006--local-socks-proxy-interrupted-the-first-e5-download).
  Handed the implementation off for maintainer review.
- **2026-11-20 · Independent review.** Confirmed the labeled baseline and reproduced two CLI defects. Reopened step 01.5 and recorded the acceptance checks above. The wider Persian PDF extraction limitation remains tracked in RB-005.
- **2026-11-20 · Review fixes and acceptance.** Configured redirected CLI streams as UTF-8, deduplicated documents by stable content ID, added subprocess and ranking regression tests, reran all checks and five answerable cases, and recorded the raw run. Both review issues are resolved; waiting for maintainer review before M2.
- **2026-11-20 · Management acceptance.** Re-ran Ruff, mypy and all 16 tests. Captured real `extract` and `search` output with the default Windows redirected encoding and no UTF-8 override. Both returned zero and their decoded UTF-8 output retained the Persian evidence. Re-ran all five answerable labeled cases using the cached pinned E5 model. The mixed question with the Persian PDF repeated returned observatory page 1 and library page 1 in the first two results. Closed M1 and moved M2 to next.
