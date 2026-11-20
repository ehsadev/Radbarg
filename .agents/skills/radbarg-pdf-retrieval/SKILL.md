---
name: radbarg-pdf-retrieval
description: Work on Radbarg PDF extraction, Persian and English text normalization, page-aware chunking, multilingual E5 embeddings, or passage ranking. Use for ingestion and retrieval changes and for diagnosing incorrect source pages.
---

# Radbarg PDF retrieval

Read [architecture](../../../docs/architecture.md) and the active milestone in [roadmap](../../../docs/roadmap.md).

## Workflow

1. Reproduce the failure with a small redistributable PDF or a synthetic fixture. Inspect page text and retrieval ranks independently. For Persian, verify actual reading order and mixed-script content against the PDF, including pages with half-spaces or alternate letter forms when relevant.
2. Keep one-based physical page numbers through extraction, chunking and ranking. Keep normalized search text separate from the original extracted excerpt when the two differ. Verify that skipped pages preserve the physical page numbers of later pages.
3. Keep chunks page-local for the baseline. Use the E5 tokenizer and reserve space for model-required prefixes and special tokens. Apply `query:` and `passage:` to the matching inputs in both languages. [Model card](https://huggingface.co/intfloat/multilingual-e5-small)
4. Test ranking with deterministic embeddings. Use annotated Persian and English examples for model experiments. When switching to Qdrant, verify that ranking still carries correct metadata and respects server-side access filters.

Record the input case, expected evidence and observed outcome. Use [the evaluation protocol](../../../docs/evaluation.md) for cross-model, chunking or ranking comparisons.
