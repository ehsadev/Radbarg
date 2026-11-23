# M6 · Accounts, OCR and subscriptions

**Status:** Planned.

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

## Acceptance checklist

- [ ] 06.1 Implement and verify identity and authorization.
- [ ] 06.2 Implement and evaluate bounded OCR extraction.
- [ ] 06.3 Integrate OCR with retryable owned-document ingestion.
- [ ] 06.4 Implement subscription entitlement, gifts and test access.
- [ ] 06.5 Implement personal provider settings and subscription-gated hosted models.
- [ ] 06.6 Integrate billing and implement permission-checked administration and audit.

## Activity and review

**2026-11-21 · Scope recorded and OCR slice prototyped.** Added the requested Google and email registration, monthly subscriptions, gifted and test access, user-configured compatible providers, hosted model access and administration to the roadmap. The bounded Persian/English OCR adapter and worker integration are implemented, including native/OCR provenance and image-only PDF handling. Synthetic tests cover mixed and all-scanned pages. A real Tesseract check on a synthetic English scan returned page 1 and OCR provenance but missed text at the line end; representative scan quality and Persian OCR remain unverified, so 06.2 is not accepted yet. No identity/email/payment provider, billing currency, quota values or public deployment assumptions have been selected. M6 still needs identity and authorization first, followed by entitlements, provider settings and admin/payment audit.
