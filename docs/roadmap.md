# Development dashboard

**Current state:** M0, M1, and M2 have completed planned checks. M2 is ready for maintainer review. M3 is in progress: dataset, scorer, and frozen retrieval baseline are verified (3/4 steps). **Progress: 2 of 6 milestones complete.**

**Next action:** Run the controlled M3 chunk-size comparison for step 03.4; return to M2 maintainer review at the M3 milestone boundary.

## Execution order

| Order | Milestone | Status | Verified steps | First deliverable |
|---|---|---|---|---|
| 00 | [M0 · Project scaffold](milestones/00-scaffold.md) | Complete | 4/4 | Runnable package, CLI and repository guidance |
| 01 | [M1 · PDF and retrieval](milestones/01-pdf-retrieval.md) | Complete | 5/5 | Ranked excerpts with physical PDF page numbers |
| 02 | [M2 · Grounded answer](milestones/02-grounded-answers.md) | Ready for review | 4/4 | Cited answer or explicit insufficient-context result |
| 03 | [M3 · Evaluation](milestones/03-evaluation.md) | In progress | 3/4 | Versioned dataset and reproducible comparison |
| 04 | [M4 · API and persistence](milestones/04-api-persistence.md) | Planned | 0/5 | Owner-scoped document lifecycle and persistent search |
| 05 | [M5 · Conversations and delivery](milestones/05-conversations-delivery.md) | Planned | 0/4 | Isolated follow-ups and a reproducible Compose demo |

Open a milestone to see its requirements, ordered tasks, inputs, outputs, verification and activity log. Step counts reflect verified checklist items. The [issue log](issues.md) tracks bugs, blockers and pending verification such as the first remote CI run.
