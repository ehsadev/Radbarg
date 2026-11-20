# Radbarg Codex agent team

This directory defines project-scoped Codex subagent roles. Start from the repository root so Codex loads this configuration. `AGENTS.md` remains the source of project workflow rules.

## Roles and assignments

| Role | Model | Effort | Intended access |
|---|---|---|---|
| projectadmin | gpt-6.2-sol | high | Coordination and project documentation |
| architect | gpt-6.2-astra | high | Read-only review |
| explorer | gpt-6-luna | medium | Read-only exploration |
| planner | gpt-6.2-sol | medium | Read-only planning |
| developer | gpt-6.2-sol | medium | Approved implementation |
| qa | gpt-6.2-sol | high | Tests and reports; no implementation edits |
| security-reviewer | gpt-6.2-astra | high | Read-only security review |
| code-reviewer | gpt-6.2-astra | high | Read-only independent review |
| documentation | gpt-6-luna | medium | Verified project records |

Model identifiers and effort levels were checked against the model catalog exposed by Codex CLI 0.171.0 on 2026-11-20. Availability can change with account and installation; recheck before relying on a role.

## Workflow

1. projectadmin reads `AGENTS.md`, `docs/roadmap.md`, the active milestone, architecture and evaluation docs.
2. For significant design work, request architect review. Use explorer for bounded code discovery. Parallelize independent read-only tasks within the three-subagent limit.
3. planner turns an approved specification into tasks with acceptance criteria and tests.
4. developer implements one bounded task. Give each writer exclusive file ownership.
5. qa runs relevant checks. code-reviewer inspects the actual diff; involve security-reviewer for trust-boundary changes.
6. projectadmin checks evidence itself, returns failed work with specific criteria, and limits repair cycles. documentation records verified results, issues and the next step.
7. Stop at a major milestone boundary for maintainer approval. Do not commit or push without authorization.

Subagent roles inherit the parent session's sandbox and approval policy. The read-only labels are behavioral instructions, not separately enforced file permissions. For enforced read-only exploration, start the whole session with `--sandbox read-only`. This also prevents documentation edits in that session. Do not weaken global security settings to make a role run.

## Starting a session

From the repository root in PowerShell:

```powershell
$env:CODEX_HOME = 'C:/Users/Ehsan/.codex'
& 'C:/Users/Ehsan/AppData/Roaming/npm/codex.cmd' -C 'D:/projects/DevEhsan/Radbarg'
```

Example first message: "Use projectadmin to inspect the current milestone and next unchecked step. Delegate bounded read-only discovery to explorer and architecture review to architect. Summarize their findings, verification gaps, and the next action. Do not edit application code."

For a read-only CLI audit:

```powershell
$env:CODEX_HOME = 'C:/Users/Ehsan/.codex'
& 'C:/Users/Ehsan/AppData/Roaming/npm/codex.cmd' exec --strict-config -s read-only -C 'D:/projects/DevEhsan/Radbarg' 'Use projectadmin for a read-only milestone audit and delegate to explorer and architect. Report only observed facts.'
```

A persisted read-only smoke session on 2026-11-20 spawned projectadmin, explorer and architect. The parent may choose whether to delegate; inspect the session transcript to confirm actual subagent use. An ephemeral session could not spawn subagents because its thread rollout was unavailable.


