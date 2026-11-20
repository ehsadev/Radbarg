---
name: radbarg-rag-evaluation
description: Create and review evidence labels, benchmark runs, retrieval comparisons, citation accuracy, and abstention measurements for Radbarg Persian and English PDF question answering.
---

# Evaluate Radbarg

Read the [evaluation protocol](../../../docs/evaluation.md) for the dataset contract and metric definitions.

## Workflow

1. Label physical PDF pages and short excerpts so evidence remains comparable after chunking changes. Include unanswerable cases, ambiguous cases, cross-language questions and cases that need several evidence units.
2. Score retrieval independently of generation. For a missed answer, inspect whether the evidence survived extraction and chunking, appeared in top K, entered the prompt, and supported the answer claims. Validate citation IDs and assess claim support separately.
3. Compare against a recorded baseline on the same labeled cases. Hold scoring and other material settings fixed. Capture model revisions, corpus and dataset versions, raw predictions and measured timings. Report provider failures separately from abstentions.
4. Slice results by language and question category. For a judge model, manually inspect a sample in both languages. Document regressions and suspected causes separately from measured results.

Keep the default tests offline. Run real-provider benchmarks when needed for the task and record what actually ran.
