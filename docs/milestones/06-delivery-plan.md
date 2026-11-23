# M6 delivery plan

This plan accompanies [the acceptance checklist](06-accounts-ocr-subscriptions.md). Start with 06.1. Work on OCR evidence and provider-independent database adapters in parallel. Integrate the slices below through the actual account API, then repeat the release checks on one migrated database.

| Workstream | Existing evidence | Remaining deliverable and ownership |
| --- | --- | --- |
| 06.1 Accounts | Domain and migration 0007, bearer ownership, controlled PostgreSQL tests | Identity agent owns the browser router and fake-adapter tests. Coordinator owns account composition, cookie ownership and server configuration. Provider adapters implement verified Google callback and verified email delivery. |
| 06.2 OCR quality | Bounded Tesseract adapter and four synthetic pages | OCR agent owns the reproducible evidence audit. Obtain labeled representative scans per language and compare excerpt coverage, character/word errors and page order before tuning. |
| 06.3 Worker | Existing fallback, revisions and owner filters | Run mixed and scanned PDF upload through worker/index/citation; verify retry, duplicate jobs, skipped physical pages and denial for a second account. |
| 06.4 Entitlements | Pure subscription, grant and quota decisions | Reuse billing snapshots. Implement durable grants and atomic usage reservations by account, quota and usage window. Publish configured plan values and enforce limits where requests enter or jobs are charged. |
| 06.5 Model access | Redacted hosted catalog | Account-scoped provider settings with authenticated encryption, managed key, redacted metadata and controlled egress. Route answers through a hosted catalog or personal provider after server-side authorization and quota checks. |
| 06.6 Billing/admin | Billing and administration services with fake stores | Billing agent owns revision 0008 and subscription/event transaction adapter. Follow with provider verifier, authenticated admin routes and durable append-only audit. |

## Local acceptance scope

The maintainer selected local acceptance using controlled email, identity, model
and payment providers. No commercial provider, currency or production quota
values are selected. Use fixture plans and controlled adapters in acceptance
tests. Track public deployment, actual scan quality and provider sandbox
verification as release work.

## Account acceptance

Use `users.id` as the document, conversation and entitlement owner. Keep the local factory available for the local demo. An account deployment must explicitly configure an HTTPS public origin and have no local-owner fallback. Mutating browser requests require the configured Origin. Issue HttpOnly, Secure, host-only cookies. Reject unverified provider claims, invalid state, nonce mismatch and expired or replayed credentials. An email link can open a confirmation page and be redeemed by POST; GET must have no sign-in side effect. Verify logout revokes persisted sessions. Test same-email Google identities remain separate until explicit authenticated linking. Cover cookie-based upload, list, query, delete and conversation access with two accounts. Finish rate limiting, recovery and retention before public exposure.

## OCR acceptance

Use licensed samples and record source, SHA-256, physical page and transcribed ground truth. Freeze fixtures before tuning. Report language packs, command version, raster DPI, excerpt hits, CER/WER and failures by language. Keep native/OCR provenance and source excerpts through worker, index and citation. Include a mixed-script page with Latin identifiers and numerals, a low-resolution scan, and a mixed native/scanned PDF. Compare extraction independently of ranking. The existing synthetic benchmark is a reproducible smoke check and representative scan acceptance requires separate evidence.

Run `uv run --locked --offline python -m scripts.check_m6_ocr --output data/local/m6-ocr.json`
with Tesseract `eng` and `fas` available. The audit creates clean 200-DPI pages
and 110-DPI JPEG-recompressed pages from the same CC0 labels. Its CER and WER
compare labeled excerpts against the closest normalized OCR substring. A
Tesseract 5.3.0 run matched 3/3 English and 1/3 Persian excerpts for each profile.
Persian CER/WER were 23.3%/37.5% on clean rasterization and 4.9%/9.4% on degraded
rasterization. Runtime defaults await more labeled evidence.

## Commerce and providers acceptance

Billing first persists verified event IDs by provider and keeps one locked snapshot per provider/subscription. Test duplicates, different subscriptions, equal/older revisions, account reassignment and rollback. Provider adapters map externally verified identifiers to internal accounts and configured plans. Document currency, renewal, past-due, cancellation, refund and test/live separation before enabling payment. Exercise signed sandbox deliveries with the selected provider.

Define quota units and plan values in server configuration. Use a durable atomic reservation keyed by operation so concurrent requests and retries only charge once. Test exact limit, first excess, retry and cross-account isolation. Persist gifts and test grants with issuer, reason, expiry and revocation. Require action-specific administrator permissions from server-side roles; write each permitted mutation and its audit record in one transaction. Audit metadata must exclude provider credentials, document content and free-form private notes.

For hosted models, expose model ID and label; resolve provider and endpoint from trusted configuration. For personal models, persist a per-account encrypted key, return only configured state and enforce outbound destination policy on actual transport, including redirects and DNS changes. Verify denial before provider calls, key rotation/redaction and quota integration with offline substitutes before connecting a real catalog.

## Merge and release checks

1. Run locked sync, Ruff, format, strict mypy and offline pytest. Run migration upgrade from 0007 and integration tests on disposable PostgreSQL 17. Verify migration downgrade/reapply on disposable data where supported.
2. Exercise a full two-account login, upload, index, query, citation and deletion flow through the documented entry point. Record which external services were real and which were controlled substitutes.
3. Review M2 claim-to-citation support and abstention with a configured model, and review M3 frozen results and failure slices. Keep their acceptance separate from M6.
4. Mark a milestone checkbox only when its planned checks have recorded outcomes. Open configuration decisions are the public origin, Google client, mail transport, payment provider/currency, quotas, hosted inventory, retention/recovery policy and representative scan input. Credentials remain outside Git.

## Verification matrix

| Work | Reproduction | Expected evidence |
| --- | --- | --- |
| 06.1 | `pytest tests/test_identity_http.py tests/test_account_api.py tests/integration/test_postgres_identity.py` | Both linking directions bind to a signed-in account. Callback replay and wrong browser/account are rejected. Cookie mutations require the configured Origin. |
| 06.2 | `python -m scripts.check_m6_ocr --output data/local/m6-ocr.json` | Clean and degraded results are tabulated by language; an excerpt metric can expose omissions that CER hides. |
| 06.3 | `pytest tests/test_ocr_ingestion.py tests/integration/test_postgres_document_registration.py` | Mixed OCR retries, indexed provenance, original document and page 2 citation; persistent queue and owner filtering. |
| 06.4 | `pytest tests/test_entitlements.py tests/test_ingestion_worker.py tests/integration/test_postgres_usage.py` | Subscription/gift/test precedence, concurrent reservation with one winner, idempotent job reservation and worker denial before publication. |
| 06.5 | `pytest tests/test_provider_settings.py tests/test_account_answering.py tests/integration/test_m6_composition.py` | Encrypted settings are redacted and isolated. Hosted model authorization/usage and injected personal routing are verified with controlled providers. |
| 06.6 | `pytest tests/test_administration_http.py tests/integration/test_postgres_administration.py tests/integration/test_postgres_billing.py tests/integration/test_m6_composition.py` | Authorization comes from session roles; grants and audit are atomic, audit updates/deletes fail, and a signed fixture event activates access exactly once. |

Set `RADBARG_DATABASE_URL` and `RADBARG_TEST_DATABASE_URL` to the same disposable
PostgreSQL 17 database, then run `uv run --locked --offline alembic upgrade head`
and `uv run --locked --offline pytest -q`. This exercises a credential-free
local flow with controlled external adapters. Local app startup still defaults
to single-user mode; the account-mode configuration in the README is opt-in.

## Open release work

- Identity and deployment. Verify Google and SMTP on the configured HTTPS origin, enforce abuse controls and account recovery, and establish retention and credential handling before exposure.
- OCR quality. Add representative licensed Persian and English scans, diagnose the two Persian excerpt misses and re-evaluate matching before changing raster or language defaults.
- Plans and storage. Select production limits, currency and renewal behavior. Define aggregate storage accounting, request-level idempotency for answer delivery, and what consumes quota when generation fails.
- Provider traffic. Connect personal settings to an independently verified egress transport with destination/redirect/DNS controls. The local composition accepts an injected trusted factory; account deployment leaves this factory unconfigured. Validate actual hosted inventory including NVIDIA before publishing a catalog.
- Billing. Select and verify the real provider's signature verifier, delivery policy, product mapping and end-to-end sandbox integration. The generic webhook is mounted in the controlled test composition.
- Review. Finish maintainer review of M2 and M3. The M3 corpus validation passed for 101 cases; the recorded run still identifies cross-language recovery as weak. No live model-quality benchmark was run for this local delivery.
