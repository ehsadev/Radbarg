# M6 · Accounts, OCR and subscriptions

**Status:** Local acceptance verified with controlled external services. Public deployment remains pending.

**Delivery plan:** [Workstream assignments, contracts and acceptance checks](06-delivery-plan.md).

**Depends on:** [M4](04-api-persistence.md) for persistent ownership and ingestion.

**Goal:** Extend the local single-user document service into an account-based product with reliable scanned-PDF processing, access plans and accountable administration.

## Requirements and decisions to settle

- Offer Google sign-in and passwordless email registration with the shortest secure onboarding flow. Keep a stable internal user ID and allow a user to link both methods safely.
- Ensure every account can access only its own files and conversations. Add admin access through explicit permissions and an audit trail.
- Detect image-only or low-text PDF pages and route them through bounded Persian/English OCR. Preserve physical page numbers and citation excerpts across native extraction and OCR.
- Support monthly subscriptions, gifted time-limited access, and an explicitly marked test entitlement that administrators can activate and revoke.
- Define privacy, retention, account recovery, session security, billing lifecycle, quotas and entitlement precedence before public exposure.
- Keep identity, billing, OCR and administrative policy in application modules with provider SDKs and HTTP endpoints at the edges.
- Offer two model access paths: an account-managed OpenAI-compatible endpoint configured with user-selected base URL, model ID and API key; and Radbarg-hosted models, including NVIDIA models, available without a user key when the subscription entitlement permits them.
- Encrypt saved user keys, expose only a redacted connection state, validate compatible endpoints against SSRF, and enforce model catalog and usage limits server-side.

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 06.1 Identity and authorization | M4 owner model; Google OIDC and email-link requirements. | User identities, verified email flow, secure session boundary, account linking and owner dependency. | Offline tests for callback state/nonce, single-use expiring links, account linking, session lifecycle and cross-user denial. Controlled provider substitutes for integration tests. |
| 06.2 OCR extraction | Existing PDF extraction contract; representative Persian and English scanned PDFs. | Page-level OCR fallback with bounded resources and provenance. | Offline tests with synthetic page images and recorded expected page numbers. Run and record a real OCR quality sample before selecting defaults. |
| 06.3 OCR ingestion integration | 06.1 ownership and 06.2 page output; M4 worker and index contracts. | Retryable OCR jobs feeding the existing chunk/index path. | Verify mixed native-text/scanned pages, repeated jobs, failure recovery, page citations and owner isolation. |
| 06.4 Plans and entitlements | Product plans, usage quotas, subscription and grant lifecycle decisions. | Monthly plan model, entitlement checks, gift grant and revocable test access. | Test expiry, overlapping grants, quota boundaries and unauthorized grants without contacting a payment provider. |
| 06.5 Provider configuration and hosted model catalog | User-selected compatible endpoint fields; Radbarg hosted model inventory; subscription entitlements. | Encrypted per-account endpoint, model and key settings; subscription-gated Radbarg model catalog without user credentials. | Test secret redaction, encrypted persistence, endpoint SSRF protections, model entitlement and quota enforcement using controlled provider substitutes. |
| 06.6 Payment, administration and audit | Chosen payment provider, currency, billing rules, admin permissions and support workflows. | Signed idempotent billing webhook adapter, permission-checked admin operations and append-only audit records. | Test valid, invalid and repeated webhooks, privilege escalation denial, audit completeness and privacy boundaries. Live sandbox check requires provider credentials. |

## Implementation sequence

1. Start with 06.1. Define stable account IDs, verified identity and explicit account linking, one-time sign-in challenges and revocable sessions. Test expiry, replay and linking offline. Add transactional persistence and connect Google OIDC and email delivery through adapters. Then verify session-derived ownership across document and conversation endpoints before enabling account access.
2. Verify 06.2 and 06.3 in parallel with account domain work. Record OCR engine, language packs, input provenance, expected excerpts and observed errors on representative scans in each language. Check repeated ingestion and source metadata through citations. Verify API isolation once account ownership is wired.
3. Build the provider-independent 06.4 policy in parallel. Use explicit grant windows and quota inputs. Connect durable grants and atomic usage accounting once account storage and plan values are available.
4. Use the 06.1 and 06.4 contracts for 06.5. Verify account-scoped settings, encrypted credentials, redacted responses, outbound destination restrictions, hosted model eligibility and quota accounting with offline substitutes.
5. Build permission and audit policy for 06.6 around stable account IDs and grants. Wire signed, idempotent billing events once the payment provider and currency are selected. Exercise reordered and repeated events and check audit records for credential and private data leakage.

M2 already passed the public CLI smoke check with a controlled provider. Its next review checks whether live Persian and English responses and abstentions are supported by their excerpts. M3 already has two recorded frozen retrieval runs and passed validation again on 2026-11-23. Its next review checks the comparative results and documented failure cases. Maintainer review for both milestones remains open.

## Acceptance checklist

- [x] 06.1 Verify local browser identity and authorization with controlled providers.
- [x] 06.2 Execute and record bilingual bounded OCR evaluation on generated fixtures.
- [x] 06.3 Verify local retryable owned-document OCR, indexing and citations.
- [x] 06.4 Verify durable subscription, gift and test access with local quota enforcement.
- [x] 06.5 Verify encrypted per-account settings and hosted/personal routing with controlled providers.
- [x] 06.6 Verify simulated signed billing delivery, permission-checked administration and durable audit.

## Activity and review

**2026-11-23 · Local scope and implementation.** Added configured account mode, browser email and Google sign-in and explicit account linking. Added PostgreSQL revisions 0008–0011 for billing, grants and append-only audit, encrypted provider settings and usage reservations. The account API applies file-size and answer limits from active access; account-mode workers reserve page usage by job ID before indexing. The hosted model uses a server-configured route and requires an active subscription. Personal settings decrypt only for an injected provider factory; the server does not make personal outbound requests. The billing router accepts a verifier port, and the integration fixture signs its own event. Local verification uses disposable PostgreSQL, controlled email/OIDC and model transports, and a bounded simulated payment event. See [the local verification matrix and release handoff](06-delivery-plan.md#verification-matrix).

**2026-11-23 · OCR evaluation.** Added an opt-in audit with paired 200-DPI clean and 110-DPI JPEG-recompressed synthetic pages. Tesseract 5.3.0 recovered 3/3 labeled English and 1/3 labeled Persian excerpts in both profiles. The controlled worker retry test retains the original owner and document ID and resolves an OCR citation to physical page 2. Real Persian scan quality remains an open release issue. [RB-017](../issues.md#rb-017--ocr-quality-and-multi-user-product-decisions)

**2026-11-23 · Final local verification.** All 165 tests passed against disposable PostgreSQL 17. The migration chain upgrades from 0007 to 0011, downgrades to 0007 and upgrades again. Locked dependency sync, Ruff lint and format, and strict mypy passed. The test client emitted two deprecation warnings for per-request cookies in a browser-binding test. The M3 validator passed all 101 cases; rescoring both frozen prediction files reproduced the committed scores exactly. Live model quality, payment and authentication provider verification remain outside the agreed local scope.

**2026-11-23 · Account storage and API ownership.** Added the identity service for email challenges, explicit linking and revocable sessions; browser-bound OIDC challenges use state, nonce and PKCE. PostgreSQL migration `0007_account_identity` adds identity, challenge and session storage while retaining existing owner IDs. The account API factory uses persisted bearer sessions for document and conversation ownership. Controlled tests cover missing and expired sessions and cross-account document and conversation access. PostgreSQL 17 tests cover concurrent account creation, durable session revocation, OIDC callback exchange with a controlled adapter and actual cross-account conversation access. The first concurrent test exposed a scalar read of a two-column result. It was corrected and the rerun verified stable creation time and zero orphan candidate accounts. Live Google token exchange, email delivery, browser cookie/CSRF integration and account recovery are pending.

**2026-11-23 · Commercial and administrative domains.** Added subscription, gift and test entitlement rules, quota decisions, a redacted hosted-model catalog, permission-checked admin operations, and verified billing-event application with duplicate and revision checks. Controlled tests cover grant expiry and revocation, cross-account denial, audit rollback, model visibility and billing event ordering. The provisional precedence is subscription, then gift, then test grant. Production quota values, durable grant/usage/audit and billing adapters, personal provider key storage, outbound destination controls and hosted-model routing are pending.

**2026-11-23 · Verification and review.** The staged M4/M5 baseline passed 116 tests with four opt-in database tests skipped. The final suite passed all 127 tests against a disposable PostgreSQL 17 instance, including nine database tests. Applied migrations through 0007, downgraded the disposable database to 0006 and reapplied 0007 successfully. Locked sync in the existing offline environment, Ruff lint and format checks, and strict mypy passed. The provider review found that debug mode logged up to 8 KiB of upstream error bodies. Removed those bodies and endpoint URLs and verified redaction with a controlled 401 test. The Compose setup is documented as local development. Live sign-in and billing verification remain pending configuration. See [RB-019](../issues.md#rb-019--concurrent-identity-sign-in-returned-an-invalid-result) for the corrected concurrency failure.

**2026-11-23 · OCR smoke check and corpus validation.** Used the cached Radbarg worker image with Tesseract 5.3.0 and `eng`/`fas` language packs, without network access. Rasterized the CC0 M1 sample PDFs at 200 DPI into image-only PDFs, preserved the original physical page positions, and passed the four labeled pages through `ocr_pdf_pages` with a Docker-backed recognizer. Exact excerpt containment after Radbarg search normalization was 3/3 for English and 1/3 for Persian. All results preserved the requested physical page and OCR provenance. On Persian page 1 the visit line was omitted and `Saba` was misread as `8202`. This was a synthetic smoke check and real scan acceptance remains open under [RB-017](../issues.md#rb-017--ocr-quality-and-multi-user-product-decisions). The seven offline OCR tests passed. M3 corpus validation passed for 101 cases, including 52 in the frozen comparison split. No new retrieval benchmark or live generation review was run.

**2026-11-21 · Scope recorded and OCR slice prototyped.** Added the requested Google and email registration, monthly subscriptions, gifted and test access, user-configured compatible providers, hosted model access and administration to the roadmap. The bounded Persian/English OCR adapter and worker integration are implemented, including native/OCR provenance and image-only PDF handling. Synthetic tests cover mixed and all-scanned pages. A real Tesseract check on a synthetic English scan returned page 1 and OCR provenance but missed text at the line end; representative scan quality and Persian OCR remain unverified, so 06.2 is not accepted yet. No identity/email/payment provider, billing currency, quota values or public deployment assumptions have been selected. M6 still needs identity and authorization first, followed by entitlements, provider settings and admin/payment audit.

**Next unfinished work:** Review M2 and M3 and gather representative Persian scans. Before public release, qualify Google and mail with the configured origin, add sign-in abuse controls and recovery policy, validate storage limits and personal outbound transport, and integrate a selected payment provider with commercial plan and currency rules.
