# M3 · RAG evaluation

**Status:** Planned.  
**Depends on:** [M2](02-grounded-answers.md). Evidence labeling begins in [M1](01-pdf-retrieval.md).

**Goal:** Produce reproducible retrieval and answer quality results for a bilingual baseline and a controlled comparison.

## Current scope and execution record

- **Starting point:** M1 provides two redistributable CC0 synthetic PDFs (one Persian, one English), a manifest and seven labeled cases. This does not yet meet the requirement for 50 representative cases; adding many paraphrases over this small corpus may measure prompt variation more than broad retrieval quality. The dataset phase must either expand the evidence corpus or explicitly report this limitation and avoid overstating representativeness.
- **Step 03.1 inputs:** the existing M1 PDF corpus, SHA-256 manifest and JSONL labels; evaluation protocol requirements for language, category, cross-language, multi-document, ambiguous and unanswerable cases.
- **Step 03.1 expected output:** versioned evaluation data with a stable schema, unique IDs, references and evidence in one-based physical pages; manifest and validation report.
- **Step 03.1 planned verification:** validate every record and cross-reference against manifest IDs; verify document hashes and evidence excerpts against extracted physical pages; report language/category/behavior coverage and total cases.
- **Step 03.2 inputs:** validated cases, retrieval ranks, generated answer records and timing/error fields.
- **Step 03.2 expected output:** deterministic scorer for evidence recall/coverage, abstention, citation mechanics and operational measures, with slice metrics and explicit denominator handling.
- **Step 03.2 planned verification:** hand-calculated fixtures covering multiple evidence units, duplicate retrieved evidence, abstention, unsupported answer, provider error and timing percentiles.
- **Step 03.3 inputs:** frozen dataset, scorer and baseline M1 retrieval/generation configuration.
- **Step 03.3 expected output:** raw per-case predictions plus versioned baseline report and configuration.
- **Step 03.3 planned verification:** every case accounted for; reproducible retrieval run with cached E5; provider-dependent answer metrics marked pending unless a declared live provider is available.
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

- [ ] 03.1 Complete and validate the labeled dataset.
- [ ] 03.2 Implement and verify evaluation metrics.
- [ ] 03.3 Run and review the baseline.
- [ ] 03.4 Run and review one controlled comparison.

## Activity and review

- **2026-11-21 · M3 started.** Read the dashboard, M3 plan, architecture, evaluation protocol and documentation workflow. The active first unchecked step is 03.1. Recorded inputs, outputs, acceptance checks and phase commit boundaries above before implementation. Initial review found only seven cases over two synthetic PDFs, below the 50-case requirement; corpus representativeness is an explicit decision/risk for this milestone.
- Implementation and checks are pending. The first review is corpus coverage and label quality.
