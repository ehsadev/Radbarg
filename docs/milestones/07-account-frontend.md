# M7 · Account browser workspace

**Status:** In progress. The browser/API boundary (07.1) is verified. The account UI implementation is delivered; workflow acceptance still needs database/worker browser verification.

**Depends on:** [M4](04-api-persistence.md) for owner-scoped documents, conversations and citations; [M5](05-conversations-delivery.md) for the local browser workspace and Compose foundation; [M6](06-accounts-ocr-subscriptions.md) for account identity, entitlements, provider settings and administration APIs.

**Goal:** Bring the account-mode APIs into a browser workspace so a signed-in user can manage their own PDFs and conversations, ask grounded questions with page citations using the account's available model route, and see useful account/access states. Keep the current loopback learning demo usable as a distinct local mode unless implementation review approves consolidating it.

## Verified baseline and gaps

- The existing [README browser demo](../../README.md#run-the-browser-demo) is served by `demo.server` and is a local, loopback single-user workspace. Its static UI covers PDF upload, local library/search, pipeline inspection, model selection and cited answers. It does not use the M6 account APIs.
- The account-mode FastAPI composition in `src/api/server.py` mounts authentication and owner-scoped document/conversation routes. The static account workspace is mounted at same-origin `/app/*`, and `/` redirects to `/app/account/` (07.1 verified).
- Browser identity routes include `GET /auth` and `GET /auth/redeem` HTML pages; `GET /auth/session` returns `{authenticated:false}` or `{authenticated:true, account_id}` with no-store headers; `POST /auth/email`, `/auth/email/link`, `/auth/redeem`, `/auth/link/redeem`, `/auth/google`, `/auth/google/link`, and `/auth/logout`; plus `GET /auth/google/callback`. Session auth is an HttpOnly cookie. Static paths, restrictive CSP, callback, origin and logout behavior were covered by targeted HTTP smoke checks; full browser flow remains pending.
- Document routes are `POST /documents` (multipart field `upload`, returns `document_id` and `status`), `GET /documents` (cursor-paginated `{documents,next_cursor}`), `GET /documents/{document_id}`, and `DELETE /documents/{document_id}`. Account upload limits are enforced server-side.
- Conversation routes are `POST /conversations` (`{title}`), `GET /conversations`, `GET /conversations/{id}/messages`, and `POST /conversations/{id}/messages` (`{content}`). Message views include status and citations with server-resolved document name, physical page number, excerpt, provenance and availability. Account model access may return 403, quota exhaustion 429 and provider failure 502.
- Provider settings, when configured, use `GET/PUT/DELETE /account/provider`. GET returns redacted state or null; PUT accepts `endpoint_origin`, `model_id`, and `api_key`; responses never return credentials. This is configuration persistence only: M6 records that there is no personal outbound transport configured in the server.
- Admin routes, when configured, include account lookup, grant issue/revoke, and support-status update under `/admin`. They are permission-checked server-side. No billing checkout/customer portal UI or billing API is mounted by the current `src/api/server.py` account composition; `billing.http` is a provider-neutral webhook boundary, not a browser billing flow.
- [RB-020](../issues.md#rb-020--account-ui-cannot-open-the-original-pdf-source) tracks the missing owner-scoped PDF view/download route: citations can display trusted metadata, but cannot open the original PDF at its physical page.

These are source-inspected contracts; they do not establish that every optional route is enabled in a given environment. Before implementation, confirm route availability against the configured account app and its OpenAPI/schema or controlled test client.

## Requirements and contract decisions

- Use same-origin browser requests with credentials for cookie-authenticated actions. Preserve the origin checks on state-changing requests; do not put session tokens in browser storage or URLs.
- Establish signed-in/anonymous UI state using `GET /auth/session`, which returns only authentication state and, when signed in, account ID with no-store headers.
- Keep the account workspace distinct from local demo storage and make the active mode and API origin clear. Never imply that a locally stored demo document belongs to the signed-in account.
- Provide account workflows for sign-in, sign-out, document upload/list/status/delete, conversation create/list/history/ask, and citation rendering with physical page number, excerpt, provenance and availability. Preserve server-provided citation data; do not infer document ownership or resolve citations client-side.
- Represent loading, empty, unauthenticated, upload limit/size errors, OCR/ingestion states, unavailable model access, quota exhaustion and provider failures in understandable UI states. Do not display secrets returned from form state after save; clear key input on completion/error as appropriate.
- Surface optional controls only when their route is configured or capability has been established. Admin visibility is a convenience; the server remains the authorization boundary.
- Serve the account workspace from the same API origin at `/app/*`, with `/` redirecting to `/app/account/`; use `/auth/session` for signed-in state. Verify the implementation serves the account UI and does not unintentionally repurpose the standalone local demo. Avoid weakening the production origin check.
- Keep accessibility and bilingual Persian/English layout requirements in scope: keyboard operation, labels/status announcements, right-to-left rendering for Persian content, and legible citation/page metadata.
- The account API currently exposes document metadata and citation fields but no observed authenticated PDF download/view route. Direct opening of a cited PDF at its physical page is therefore not an acceptance requirement for the initial UI; add a safe owner-scoped route in a separately recorded contract change if source navigation is required.

## Ordered plan and verification

| Step | Inputs | Expected output | Planned verification |
|---|---|---|---|
| 07.1 Confirm browser/API boundary | M6 routes and account app composition; local Compose config. | Same-origin `/app/*` serving, `/` redirect and `/auth/session` contract `{authenticated:false}` or `{authenticated:true, account_id}`; source-inspected document/conversation route contracts. | **Verified:** selected HTTP smoke covered static paths, CSP, session, callback, origin and logout. Targeted tests and static checks listed in Activity and review passed. Optional provider/admin routes are not part of this UI slice. |
| 07.2 Build account shell and authentication states | 07.1 contract; existing static UI conventions; `/auth` email/Google routes and callback behavior. | Account workspace shell with sign-in entry, signed-in state, logout, and actionable errors. | Browser/manual check using controlled email/OIDC adapters: anonymous state, email-link request, callback/redeem return, expired link, sign-out, refresh and session expiry. Live provider checks remain separately gated on credentials. |
| 07.3 Add owned document library | Document route schemas, upload limits and status enum; citation contract. | Account-scoped upload, paginated list, status refresh and deletion, with clear OCR/processing/failure states. | Pending controlled API/browser checks for valid and invalid PDFs, oversize/quota rejection, cursor pagination, async status transitions, delete, and cross-account denial. Verify citation metadata displays the physical page; PDF navigation is tracked separately in RB-020. |
| 07.4 Add conversations and grounded answers | Conversation/message route schemas, answer status and citation fields, hosted/personal access policy. | Create/select conversation, load history, submit question, render answer status and available/unavailable citation metadata. | Pending full browser/API run with database and worker: verify empty history, success with citations, unavailable citation, physical page/excerpt display, 403 access, 429 quota, 502 provider error, reload persistence and cross-account denial. Do not rerun retrieval benchmarks unless retrieval behavior changes. |
| 07.5 Add optional account settings and admin surfaces | Redacted provider settings schema; optional route configuration; permission-checked admin schemas. | Clearly optional provider settings and (if explicitly included) constrained admin support/grant screens; no secret readback. | Controlled API/UI checks for absent route, redacted GET, save/delete, invalid provider settings, non-admin 403 and admin success. Do not add checkout or imply billing integration absent a selected provider and mounted route. |
| 07.6 Local end-to-end handoff | Completed UI and M6 disposable PostgreSQL/controlled-provider setup. | Reproducible local account workspace instructions, known limitations and next action. No checkout or billing UI is in scope because account composition mounts no browser billing route and no provider is selected. | Start documented local services, complete an account-flow upload-to-cited-answer run with controlled auth/model adapters, verify a second account is isolated, and run the relevant lint/type/test checks. Record commands, environment and actual results below. |

## Ownership and likely files

Expected implementation ownership is for the implementation task to assign; this plan does not assert current ownership. Candidate areas are:

- Account browser shell and assets under `src/demo/static/account/` and `src/demo/static/workspace/`, served by `src/api/frontend.py`.
- Account UI serving/composition under `src/api/` and/or `src/demo/` only if required to mount assets and establish an explicit mode boundary.
- Focused route/UI tests under `tests/`, using controlled adapters and avoiding external credentials.
- `README.md` and/or deployment instructions for the local launch path, updated by their owner when the route is verified.

Do not edit retrieval, answer grounding, citation resolution or M6 policy to make the UI work unless a specific API gap is recorded and approved as part of the contract. Avoid changing global CSP/CORS/origin protections without a reviewed design.

## Acceptance checklist

- [x] 07.1 Record the serving, session-state and API route contracts; verify static serving and cookie/origin behavior.
- [ ] 07.2 Verify the browser authentication lifecycle with controlled identity adapters.
- [ ] 07.3 Verify owner-scoped document management and visible processing/error states.
- [ ] 07.4 Verify persistent conversations, answer error states and server-returned citation rendering.
- [ ] 07.5 Verify optional provider/admin UI only when configured and permission-checked; confirm no credential readback.
- [ ] 07.6 Record a reproducible local account demo and actual verification results; update README and dashboard.

## Coordination status

This section is maintained while the UI implementation slice is in progress. Reports must identify changed files, observed API contracts, checks actually run and unresolved decisions. A reported change is not accepted until its file diff and verification are reviewed.

| Area | Status | Acceptance evidence / open issue |
|---|---|---|
| Account sign-in | Implemented; full workflow verification pending | `src/demo/static/account/{index.html,account.css,account.js}` uses `/auth/session`, email sign-in/link, Google sign-in/link and logout. HTTP smoke covered callback, origin, session and logout behavior; full browser flow with database and controlled identity adapters remains pending. |
| Account workspace | Implemented; full workflow verification pending | `src/demo/static/workspace/{index.html,workspace.css,workspace.js}` uses same-origin `/documents`, `/conversations`, `/auth/session` and `/auth/logout` for upload/list/delete, processing state, conversation history and questions. Implementation includes status polling, deduplicated pagination, history refresh and stale-selection protection, plus message status and citation provenance/document ID. Targeted code checks passed, but full browser/API workflow with database and worker remains pending. |
| Optional settings/admin | Deferred from initial UI slice | No provider-settings or admin controls are currently in the delivered UI. Account composition conditionally exposes these endpoints; any later UI needs explicit capability handling and redacted-secret behavior. No checkout/billing UI is in scope. |

## Activity and review

**2026-11-24 · UI implementation and targeted verification.** The delivered account UI adds same-origin `/app/account/` sign-in assets and `/app/workspace/` assets, with `/` redirected to account sign-in and `/auth/session` exposing only authentication state and account ID. Auth UI uses the current session, email/Google sign-in and linking, and logout. Workspace calls the owner-scoped document and conversation routes and logout. Per QA/parent report, 42 targeted tests passed; targeted Ruff, format, mypy, Node syntax and diff checks passed. Selected HTTP smoke covered static paths, CSP, session, callback, origin and logout. **07.1 is verified.** Browser/API acceptance for authentication, document and conversation workflows still requires account mode with database and worker. Optional provider settings/admin UI is deferred; checkout/billing UI remains out of scope. [RB-020](../issues.md#rb-020--account-ui-cannot-open-the-original-pdf-source) records that source PDFs cannot yet be opened at citations because no owner-scoped PDF view route exists.

**Next unfinished step:** 07.2, verify the complete authentication lifecycle in the browser using controlled email/OIDC adapters. Continue with the account document/conversation workflows once the database and worker are running.
