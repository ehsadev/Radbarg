# M3 evaluation corpus

Version `m3-v3` contains two original synthetic CC0 PDFs: a 25-page English
community guide and a 25-page Persian guide. Each page carries one fact, which
lets labels identify a stable physical-page evidence unit. Each fact is followed
by repeated generic context text, so changing the chunk budget changes whether
facts share chunks with background. The checked-in PDFs,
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

The 101 cases include 50 same-language direct lookups over 50 page-specific
evidence units, 26 cross-language lookups (13 in each direction), five
two-evidence questions, ten unanswerable cases and ten ambiguous cases. The
development split has 49 cases; the frozen comparison split has 52. Evidence
units are disjoint across splits. Comparison facts are not duplicated as
translations in both PDFs: cross-language questions target evidence that exists
only in the opposite-language document, and direct questions use their source
language. Do not tune on the comparison split.

This is a controlled learning benchmark, not a representative sample of real
PDFs or user questions. Its domain coverage is limited to five synthetic
community institutions, and Persian evidence labels preserve the application's
raw extracted fact text (including any font mapping artifacts). Version 2 added
the repeated background used by the controlled chunk-size comparison. Version 3
corrects cross-language labels after the v2 diagnostic run revealed that paired
translations in both PDFs confounded the cross-language slice. The v2 run is
not an M3 result and was not committed. Use v3 for the baseline and comparison.
Use the existing M1 corpus for its distinct observatory and library examples.
