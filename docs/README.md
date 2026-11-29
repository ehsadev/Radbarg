# Radbarg documentation

Start with the [dashboard](roadmap.md) for the current milestone, verified progress and next action. Use the [issue log](issues.md) to follow bugs, blockers and pending checks across milestones.

| Topic | Documentation |
| --- | --- |
| Orientation | [System architecture](architecture/overview.md), [module inventory](architecture/module-map.md), [integrations](architecture/integrations.md) |
| Processing | [Data flow](workflows/main-workflows.md), [request sequences](workflows/sequence-diagrams.md), [evaluation](evaluation.md) |
| Interfaces | [HTTP API reference](api/api-reference.md), [architecture contracts](architecture.md), [persistence model](database/schema.md) |
| Operations | [Deployment and configuration](deployment/deployment-guide.md), [security model](security/security-model.md) |
| Development | [Getting started](development/getting-started.md), [contribution guide](development/contribution-guide.md) |

## How to record work

Each numbered file under `milestones/` combines the execution plan and the record of what actually happened.

- **Before work** — Add missing requirements and acceptance criteria. Update the ordered checklist with the inputs, expected output and planned check for each affected step.
- **After work** — Link the actual outputs and record checks with the command or procedure, environment when relevant, and observed result. A step is complete when its output and acceptance check have been verified. Mark checks that did not run as pending or skipped and give the reason.
- **After a decision, failure or review** — Add a dated activity entry with the decision or finding, its effect and any next action. Link bugs and blockers to the issue log so their status and verification stay in one place. Keep secrets and private PDF content out of these records.
- **When product scope changes** — Update the dashboard, architecture and affected milestone sequence. Keep provider, quota and operational choices marked as undecided until confirmed with evidence or product requirements.
- **At handoff** — Update the milestone status and next action. Keep the dashboard in sync when those fields or verified counts change.

## Project references

- [Architecture and data contracts](architecture.md)
- [RAG evaluation protocol](evaluation.md)
- [Tooling, skills and primary sources](agent-toolkit.md)
- [Instructions for coding agents](../AGENTS.md)
