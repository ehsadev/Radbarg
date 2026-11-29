# Development dashboard

**Current state:** M0, M1, M4 and M5 are complete. M2 and M3 are ready for review. M6 is verified for local use with controlled external services. M7 is in progress: same-origin account UI and session boundary are in place; browser/API workflow acceptance remains pending. **Progress: 5 of 8 milestones complete for the agreed local scope.**

**Next action:** Review M2/M3 and gather representative Persian scans. Tesseract matched all three English evidence excerpts and one of three Persian excerpts on both synthetic profiles. Public deployment and provider-specific integration remain release work.

**Portfolio demo:** The local [browser workspace](../README.md#run-the-browser-demo) accepts PDFs, stores the library and model-specific indexes, and visualizes the stages of retrieval and cited answers. It remains a single-user demo separate from the M6 account APIs; [M7](milestones/07-account-frontend.md) adds an account-aware browser workspace, with end-to-end workflow verification pending.

## Execution order

| Order | Milestone | Status | Verified steps | First deliverable |
|---|---|---|---|---|
| 00 | [M0 · Project scaffold](milestones/00-scaffold.md) | Complete | 4/4 | Runnable package, CLI and repository guidance |
| 01 | [M1 · PDF and retrieval](milestones/01-pdf-retrieval.md) | Complete | 5/5 | Ranked excerpts with physical PDF page numbers |
| 02 | [M2 · Grounded answer](milestones/02-grounded-answers.md) | Ready for review | 4/4 | Cited answer or explicit insufficient-context result |
| 03 | [M3 · Evaluation](milestones/03-evaluation.md) | Ready for review | 4/4 | Versioned dataset and reproducible comparison |
| 04 | [M4 · API and persistence](milestones/04-api-persistence.md) | Complete | 5/5 | Owner-scoped document lifecycle and persistent search |
| 05 | [M5 · Conversations and delivery](milestones/05-conversations-delivery.md) | Complete | 4/4 | Isolated follow-ups and a reproducible Compose demo |
| 06 | [M6 · Accounts, OCR and subscriptions](milestones/06-accounts-ocr-subscriptions.md) | Complete locally | 6/6 | Controlled multi-user account, OCR, entitlement and administration flows |
| 07 | [M7 · Account browser workspace](milestones/07-account-frontend.md) | In progress | 1/6 | Account APIs available through a browser workspace |

Open a milestone to see its requirements, ordered tasks, inputs, outputs, verification and activity log. Step counts reflect verified checklist items. The [issue log](issues.md) tracks bugs, blockers and pending verification such as the first remote CI run.
