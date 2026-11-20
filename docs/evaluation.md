# RAG evaluation

Start labeling passages during M1 so retrieval can be measured independently of answer generation. Aim for at least 50 representative questions by M3.

## Data

- Use a versioned, redistributable corpus. Keep a manifest with a stable document ID, original source, license and file SHA-256. Keep private PDFs and provider secrets outside the repository.
- Each JSONL case should have `id`, `question`, `question_language` (`fa`, `en` or `mixed`), `category`, `expected_behavior` (`answer`, `abstain` or `clarify`), `reference_answer` and `evidence`.
- Versioned benchmark cases also record a `split` (`development` or frozen `comparison`). Keep evidence units disjoint across splits so paraphrases or cross-language variants cannot leak comparison evidence into development tuning.
- Each evidence entry identifies a stable `document_id`, one-based physical `page_number` and a short `excerpt`. Add a short label note if multiple alternate passages are valid. Evidence labels should survive a change in chunking.
- Cover direct lookup, multiple sections, multiple documents, questions with no answer, and ambiguous questions. Include Persian-to-Persian, English-to-English and cross-language cases. Record the evidence languages as well as the question language.
- Use a small development subset for iteration and reserve a fixed comparison set before tuning. Record which cases were excluded or relabeled and why.

## Metrics

| Metric | What to measure |
|---|---|
| Recall@5 | For an answerable case, the fraction of required evidence units represented in the top five chunks. Average across cases. Count duplicate hits once per evidence unit. |
| Evidence coverage | Fraction of answerable cases where the retrieved passages cover every required evidence unit. Useful for multi-document questions. |
| Citation accuracy | Fraction of cited claim–source pairs where the referenced excerpt actually supports the claim. Report unsupported uncited claims separately. |
| Unsupported answer rate | Fraction of unanswerable cases in which the system emitted a substantive answer instead of abstaining. |
| Correctness | Compare generated answers to reference answers with a documented rubric. Score ambiguity/clarification cases separately. |
| Performance | Record ingestion duration, query latency (p50 and p95), tokens and provider cost when applicable. |

Define how chunk text matches labeled evidence before running a comparison. Treat infrastructure and provider failures as errors and report their rate. Report counts and metrics by language and question category along with totals. Add MRR, Precision@K or nDCG when their ranking question and relevance labels justify them.

## Report a run

1. Record code revision, corpus and dataset versions, embedding model/revision, LLM, prompt/config, chunk size, overlap, K and runtime environment.
2. Keep raw predictions, references, retrieval ranks and measured timings for inspection. Record the scoring rubric and any model used as a judge. Manually review a sample of Persian and English judgments.
3. Hold dataset, scorer and other relevant settings fixed for a controlled comparison. Explain a few concrete errors and how each relates to extraction, retrieval, generation or attribution.
4. Record actual measured results and abstention behavior in the README when the benchmark is reproducible.
