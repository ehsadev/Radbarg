# M5 · Conversations and delivery

**Status:** Planned.  
**Depends on:** [M4](04-api-persistence.md).

**Goal:** Deliver an isolated conversation flow with a reproducible local setup, evaluated examples and documented limitations.

## Requirements

Persist conversations and messages under the authenticated owner. Support follow-up questions, validated citations and a clear policy for history when a source document is deleted. Run the app from a clean Docker Compose setup.

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 05.1 | Authenticated user and conversation lifecycle requirements. | Create, ask and history endpoints backed by persistent messages. | Test validation, missing conversations and access denial across users. |
| 05.2 | Prior dialogue, follow-up question and eligible source documents. | Context-aware search and cited answer limited to accessible evidence. | Verify a follow-up that depends on prior dialogue and history behavior after a source is deleted. |
| 05.3 | Application and service configuration. | Docker Compose setup with migrations, durable storage and setup instructions. | Start from clean volumes, ingest public samples and answer through the API. |
| 05.4 | Actual evaluation report, reproducible examples and final test results. | Portfolio README, demo and documented limitations. | Re-run setup and the final suite. Verify that published claims match recorded measurements. |

- [ ] 05.1 Implement and verify conversation routes.
- [ ] 05.2 Verify follow-ups and deleted-source behavior.
- [ ] 05.3 Verify clean Compose setup.
- [ ] 05.4 Review and publish delivery materials.

## Activity and review

Implementation and checks are pending. The first review covers conversation retention and citation history.
