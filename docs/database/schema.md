# Persistence model and schema

[Alembic revisions](../../migrations/versions) are the PostgreSQL schema authority. This view shows foreign-key relationships by capability. Qdrant, PDFs and demo indexes use separate stores.

## Documents and conversations

```mermaid
erDiagram
  USERS ||..o{ DOCUMENTS : owns
  USERS ||..o{ CONVERSATIONS : owns
  USERS ||..o{ DOCUMENT_CLEANUP : owns
  DOCUMENTS ||..o{ INGESTION_JOBS : schedules
  DOCUMENTS ||--o| DOCUMENT_CLEANUP : tracks
  CONVERSATIONS ||..o{ MESSAGES : contains
  MESSAGES ||..o{ CITATIONS : contains
  DOCUMENTS o|..o{ CITATIONS : live_reference
```

- [0001–0006](../../migrations/versions) define document state, jobs and leases, cleanup, conversations, provenance and revision backoff. Document hash uniqueness is owner-scoped. Jobs are unique per document revision.
- Conversations own messages; messages own citation snapshots. Foreign keys cascade from conversation to messages to citations. The citation's live document FK can become null on deletion. Its independent original source ID, excerpt, physical page, provenance and chunk metadata remain in history.
- Cleanup rows reference both document and owner. The original PDF lives in a file store under an internal key. Qdrant stores vectors with owner, document, revision, chunk, page and excerpt payload. PostgreSQL controls visibility. The Qdrant collection is rebuildable from source PDFs and the indexing pipeline.

## Identity, access and billing

```mermaid
erDiagram
  USERS ||..o{ EXTERNAL_IDENTITIES : signs_in_via
  USERS o|..o{ IDENTITY_CHALLENGES : binds_link
  USERS ||..o{ IDENTITY_SESSIONS : opens
  USERS ||..o{ BILLING_SUBSCRIPTIONS : subscribes
  USERS ||..o{ ACCESS_GRANTS : issues
  USERS ||..o{ ACCESS_GRANTS : receives
  USERS ||..o{ ADMIN_AUDIT_EVENTS : acts
  USERS ||--o| PROVIDER_SETTINGS : configures
  USERS ||--o{ USAGE_RESERVATIONS : reserves
```

| Migration | Tables and keys |
| --- | --- |
| [0007](../../migrations/versions/0007_account_identity.py) | External identity keyed by provider/subject. Email challenges and sessions use token digests. OIDC challenges use state digests and have no user FK. |
| [0008](../../migrations/versions/0008_billing.py) | Billing events keyed by provider/event ID; subscriptions by provider/subscription ID. The event ledger has no subscription FK. |
| [0009](../../migrations/versions/0009_administration.py) | Access grants reference issuer and recipient. Audit references actor; a trigger rejects updates and deletes. |
| [0010](../../migrations/versions/0010_provider_settings.py) | One encrypted provider settings row per account. |
| [0011](../../migrations/versions/0011_usage_reservations.py) | Reservation keyed by account, quota and operation ID with a recorded UTC usage window. |

Standalone demo persistence uses [its own filesystem store](../../src/demo/store.py) with model-specific indexes and no relational schema. See [processing](../workflows/main-workflows.md), [deployment](../deployment/deployment-guide.md), and [security](../security/security-model.md).
