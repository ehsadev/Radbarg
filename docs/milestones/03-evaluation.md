# M3 · RAG evaluation

**Status:** In progress; steps 03.1–03.3 complete.
**Depends on:** [M2](02-grounded-answers.md). Evidence labeling begins in [M1](01-pdf-retrieval.md).

**Goal:** Produce reproducible retrieval and answer quality results for a bilingual baseline and a controlled comparison.

## Current scope and execution record

- **Starting point:** M1 provides two redistributable CC0 synthetic PDFs (one Persian, one English), a manifest and seven labeled cases. M3 creates a separate two-document synthetic corpus with 50 distinct facts and 101 labeled questions, and explicitly limits claims to this controlled learning corpus rather than implying broad real-world representativeness.
- **Step 03.1 inputs:** the existing M1 PDF corpus, SHA-256 manifest and JSONL labels; evaluation protocol requirements for language, category, cross-language, multi-document, ambiguous and unanswerable cases.
- **Step 03.1 expected output:** versioned evaluation data with a stable schema, unique IDs, references and evidence in one-based physical pages; manifest and validation report.
- **Step 03.1 planned verification:** validate every record and cross-reference against manifest IDs; verify document hashes and evidence excerpts against extracted physical pages; report language/category/behavior coverage and total cases.
- **Step 03.2 inputs:** validated cases, retrieval ranks, generated answer records, optional human claim/citation judgments and timing/error fields.
- **Step 03.2 expected output:** deterministic scorer for evidence recall/coverage, behavior, unsupported answer/claim rates, citation support and mechanics, human correctness, and operational measures, with slice metrics and explicit denominator handling. Human semantic judgments remain optional and are not inferred from matching text.
- **Step 03.2 planned verification:** hand-calculated fixtures covering multiple evidence units, duplicate retrieved evidence, abstention, unsupported answer, provider error and timing percentiles; reject missing/duplicate/unknown predictions and malformed measurements.
- **Step 03.3 inputs:** frozen comparison split `m3-v3`, scorer, pinned E5 revision and baseline chunk size/overlap/top-k configuration.
- **Step 03.3 expected output:** raw per-case retrieval predictions, scorer report and a run configuration with dataset/code hashes, model revision, runtime and timings. LLM generation is not run by the retrieval baseline.
- **Step 03.3 planned verification:** every comparison case accounted for; actual retrieval run with cached E5; saved outputs score offline; provider-dependent answer metrics marked not run rather than inferred.
- **Step 03.4 inputs:** same frozen cases, scorer and environment plus exactly one material retrieval change.
- **Step 03.4 expected output:** raw comparative predictions, metric deltas and error analysis.
- **Step 03.4 planned verification:** confirm same cases and all non-target settings; calculate deltas from saved outputs and record known corpus limitations.

**Execution order:** complete 03.1, commit its validated data artifact; then complete and commit scorer (03.2); then separately commit baseline (03.3) and controlled comparison (03.4). Do not push. Never include credentials, private PDFs or secrets in artifacts.

## Requirements

Version a redistributable corpus and at least 50 representative labeled cases. Report results by language and question type with evidence for important failures. Follow the [evaluation protocol](../evaluation.md).

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 03.1 | Corpus, early labels and supported question categories. | Versioned dataset with reference answers and physical page evidence, including cross-language and unanswerable cases. | Validate schema and unique IDs. Spot-check that labeled excerpts match their pages and document hashes. |
| 03.2 | Labeled cases, ranked results and answer records. | Scorer for retrieval, citation support, abstention and operational measurements. | Verify calculations on small cases with known results, including duplicate evidence and provider errors. |
| 03.3 | Frozen comparison cases and recorded baseline configuration. | Baseline run with raw predictions and metrics by slice. | Check that all cases are accounted for and investigate representative misses in both languages. |
| 03.4 | The same comparison cases and exactly one material retrieval change. | Comparative report with deltas, limitations and failure analysis. | Verify that the controlled settings match and that conclusions agree with the measured results. |

- [x] 03.1 Complete and validate the labeled dataset.
- [x] 03.2 Implement and verify evaluation metrics.
- [x] 03.3 Run and review the baseline.
- [ ] 03.4 Run and review one controlled comparison.

## Activity and review

- **2026-11-21 · M3 started.** Read the dashboard, M3 plan, architecture, evaluation protocol and documentation workflow. The active first unchecked step was 03.1. Recorded inputs, outputs, acceptance checks and phase commit boundaries above before implementation. Started with the seven M1 labels and expanded to 101 labeled cases over 50 distinct evidence facts; real-world representativeness remains limited by the deliberately synthetic corpus.
- **2026-11-21 · Step 03.1 dataset.** Added `data/m3/` with two original CC0 PDFs (25 evidence pages per language), a content-hash manifest and 101 versioned JSONL cases over 50 unique physical-page evidence units. Slices: 49 development / 52 frozen comparison; 53 English and 48 Persian questions; 50 direct lookup, 26 cross-language, 5 multi-document, 10 unanswerable and 10 ambiguous. The same evidence units do not cross the development/comparison boundary. The corpus is controlled synthetic content in five fictional institution domains; results must not be generalized to real PDF collections.
- Added `radbarg evaluate validate data/m3`. It checks schema values, unique IDs, manifest hash/document-ID agreement, safe paths, physical page existence, evidence-language consistency, normalized excerpt presence, answer/evidence consistency and split leakage. Evidence excerpts are taken from extracted fact text, with line wrapping normalized for traceability.
- Verification: `uv run --locked --offline radbarg evaluate validate data/m3` reported 2 documents, 101 cases and 50 evidence units with the slices above. The validator's three focused tests verify slice counts, a bad excerpt and a changed source hash. Broader offline suite and static checks are recorded below before commit.
- Checks: `uv run --locked --offline ruff check src tests data/m3/build_dataset.py` passed; the matching scoped format check passed; `uv run --locked --offline mypy` passed for 15 source/test files; `uv run --locked --offline pytest` passed all 30 tests. Repository-wide Ruff checks were also attempted and fail on pre-existing lint/format findings in `.codex/skills/ui-ux-pro-max`; those vendored optional-skill files were not changed. See [RB-013](../issues.md#rb-013--repository-wide-ruff-checks-include-vendored-skill).
- The active next unchecked step is 03.4: run and review a controlled chunk-size comparison on the same frozen comparison split.
- **2026-11-21 · Step 03.2 scorer.** Added provider-independent `score_run` and `radbarg evaluate score`. The scorer requires one prediction per dataset case, rejects duplicates/unknown IDs, and calculates micro evidence recall, per-case full evidence coverage, behavior accuracy, unsupported-answer rate, provider-error rate, human correctness and citation-support accuracy, answer citation coverage, invalid citation rate, manually labeled unsupported-claim measures, nearest-rank p50/p95 and available token/cost totals. Metrics are grouped overall and by question language, evidence language, category and split; every rate carries its numerator and denominator. Retrieval-only `not_run` outcomes do not inflate answer or provider-error denominators.
- Metric definitions, optional human-judgment fields and denominator rules are recorded in [the evaluation protocol](../evaluation.md). Semantic claim and citation support remains a human judgment; no lexical heuristic is reported as quality.
- Verification: hand-calculated fixtures cover two required evidence units, a duplicate retrieval hit, unsupported answer on an unanswerable case, provider error, citations, human judgments, timing and token/cost totals. Additional cases reject missing, duplicate and unknown prediction IDs and count a citation outside retrieved hits. The CLI integration test scores all 101 cases to a JSON report. `uv run --locked --offline ruff check src tests data/m3/build_dataset.py`, the matching format check, `uv run --locked --offline mypy`, and all 37 offline pytest tests passed. The dataset validator also passed for 101 cases and 50 evidence units.
- The active next unchecked step is 03.3: run the frozen 52-case retrieval baseline and preserve raw predictions/configuration.
- **2026-11-21 · Comparison corpus revisions.** M3 v1's fact-only pages produced one chunk each at budgets from 32 to 256, so v2 added generic background paragraphs and confirmed 256→50 chunks vs 128→100. A 52-case retrieval run on v2 then exposed a label flaw: comparison facts were duplicated as translations in both PDFs, so same-language matches were incorrectly counted as cross-language misses. That run is preserved locally but will not be used as an M3 result. Versioned to `m3-v3` before the final baseline: comparison facts are now distinct by language and cross-language questions target evidence only in the opposite-language PDF. The validator enforces this contract. See [RB-014](../issues.md#rb-014--cross-language-cases-had-same-language-duplicates).
- **2026-11-21 · Step 03.3 baseline.** Validated `m3-v3` (101 cases, 50 evidence units; frozen comparison split 52 cases) and ran retrieval only with cached `intfloat/multilingual-e5-small` revision `ccc66d3bcd826f577e26b9a4072cc5fe3a7ad6a3`, top-k 5, chunk budget 256, overlap 24. All 52 predictions completed without retrieval errors; generation/provider calls were not run. Evidence recall@5 was 27/52 (51.9%): English questions 14/26 (53.8%), Persian questions 13/26 (50.0%), direct lookup 26/26 (100%), cross-language 1/26 (3.8%). Median/p95 retrieval latency was 2031/2824 ms on this Windows 11, Python 3.13.16 run. Failure inspection found the misses concentrated in cross-language retrieval, with Persian extracted excerpts containing visibly corrupted glyphs; this is consistent with the known PDF text mapping limitation RB-005 and makes the score unsuitable as a broad multilingual-quality claim. Raw predictions, configuration and scorer output are committed under `reports/m3-v3/`.
- Check: `uv run --locked --offline radbarg evaluate validate data/m3` passed; scoped Ruff/format, mypy, and all 42 offline tests passed. `uv run --locked --offline radbarg evaluate score data/m3 reports/m3-v3/baseline.jsonl --split comparison --output reports/m3-v3/baseline-report.json` accounted for all 52 cases. RB-014 label correction was confirmed by validator and representative baseline inspection; the issue is resolved in the dataset contract, while cross-language retrieval quality remains a known limitation for comparison in step 03.4.
