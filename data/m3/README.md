# M3 evaluation corpus

Version `m3-v1` contains two original synthetic CC0 PDFs: a 25-page English
community guide and a 25-page Persian guide. Each page carries one fact, which
lets labels identify a stable physical-page evidence unit. The checked-in PDFs,
manifest and case file are the frozen benchmark artifacts. The source builder
can regenerate artifacts and update their content hashes with:

```powershell
uv run --locked python data/m3/build_dataset.py
uv run --locked radbarg evaluate validate data/m3
```

PyMuPDF may vary generated PDF bytes between builds (for example, embedded font
subset tags). Treat regenerated artifacts as a new dataset revision, review the
case file and manifest, and record their actual hashes; do not overwrite a
benchmark artifact used by a recorded run.

The 101 cases include 50 same-language direct lookups over 50 distinct facts,
26 cross-language lookups, five two-evidence questions, ten unanswerable cases
and ten ambiguous cases. The development split has 49 cases; the frozen
comparison split has 52. Evidence facts are not shared across splits. The
comparison set includes same-language and cross-language questions over the
same comparison-only facts; do not tune on it.

This is a controlled learning benchmark, not a representative sample of real
PDFs or user questions. Its domain coverage is limited to five synthetic
community institutions, and the Persian PDF preserves the application's raw
extraction output as evidence excerpts (including any font mapping artifacts).
Use the existing M1 corpus for its distinct observatory and library examples.
