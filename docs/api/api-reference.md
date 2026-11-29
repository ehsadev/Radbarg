# HTTP API reference

The [server factory](../../src/api/server.py) mounts the core routes in both modes. Local mode resolves one configured development owner. Account mode uses an opaque bearer session or a browser session cookie; cookie-authenticated writes require the configured Origin. FastAPI exposes its generated contract at GET `/openapi.json` and interactive docs at `/docs` and `/redoc`.

## Documents and conversations

| Method and path | Input | Success |
| --- | --- | --- |
| POST `/documents` | Multipart field `file` containing a PDF | 202 with `document_id` and current `status` |
| GET `/documents` | Optional `limit` (1–100, default 20) and opaque `cursor` | Page of owned records and next cursor |
| GET `/documents/{document_id}` | Document UUID | Owned document summary |
| DELETE `/documents/{document_id}` | Document UUID | 204 |
| POST `/conversations` | JSON with optional `title` (up to 200 characters) | 201 with conversation metadata |
| GET `/conversations` | Optional `limit` (1–100, default 20) | Owned conversations |
| GET `/conversations/{conversation_id}/messages` | Conversation UUID and optional `limit` (1–200, default 100) | `messages` history |
| POST `/conversations/{conversation_id}/messages` | JSON `{"content":"How many books can a member borrow?"}` (1–8000 characters) | User and assistant messages with statuses and citations |

[Document routes](../../src/documents/http.py) distinguish invalid cursors (400), oversize uploads (413), unsupported PDF input (415), and unavailable account upload access (403). [Conversation routes](../../src/conversations/http.py) distinguish inaccessible records (404), model access (403), quota exhaustion (429) and answer-provider failure (502). Missing or invalid account authentication produces 401. A valid abstention is an answer outcome. Citation fields include `document_id`, `document_name`, `chunk_id`, `page_number`, `excerpt`, `provenance`, and `available`. Account mode has no owner-scoped original PDF route ([RB-020](../issues.md#rb-020--account-ui-cannot-open-the-original-pdf-source)).

## Account routes

| Methods and paths | Contract |
| --- | --- |
| GET `/auth`, `/auth/redeem` | Browser HTML entry and redemption pages |
| GET `/auth/session` | No-store authentication state, including `account_id` on success |
| POST `/auth/email`, `/auth/email/link` | Request sign-in or link email using an email address; 202 |
| POST `/auth/redeem`, `/auth/link/redeem` | Redeem a supplied token; linking requires the current session |
| POST `/auth/google`, `/auth/google/link` | Start Google sign-in or linking; returns authorization URL and browser flow cookies |
| GET `/auth/google/callback` | Consume code and state with the corresponding browser flow |
| POST `/auth/logout` | Revoke the cookie session and clear the cookie; 204 |
| GET `/`, `/app/account/`, `/app/workspace/`, `/app/logo.svg` | Account redirect and static UI assets |
| GET, PUT, DELETE `/account/provider` | Conditional encrypted personal settings. PUT accepts `endpoint_origin`, `model_id`, `api_key`; readback is redacted |
| GET `/admin/accounts/{account_id}` | Conditional privileged account lookup |
| POST `/admin/grants`, `/admin/grants/{grant_id}/revoke` | Conditional privileged grant issue/revoke |
| PUT `/admin/accounts/{account_id}/support-status` | Conditional privileged status update; 204 |

See [identity](../../src/identity/http.py), [frontend](../../src/api/frontend.py), [provider settings](../../src/providers/settings_http.py) and [administration](../../src/administration/http.py) for request models. The [billing router](../../src/billing/http.py) defines POST `/billing/webhook` behind a supplied verifier; the environment-configured app leaves it unmounted.

## Standalone demo HTTP surface

The [demo handler](../../src/demo/server.py) serves the loopback UI and uses its own in-memory job IDs and file catalog.

| Method and path | Purpose |
| --- | --- |
| GET `/api/models`, `/api/documents` | Model choices and library |
| GET `/api/jobs/{id}` | Poll operation status, progress and result |
| GET `/api/documents/{id}/pdf` | Open a saved original PDF |
| POST `/api/documents` | Raw `application/pdf`, optional `name` and `embedding` query fields |
| POST `/api/sample` | Queue included sample with JSON `embedding` |
| POST `/api/ask` | Queue JSON `question`, `document_ids`, `embedding`, `generation` |
| POST `/api/openrouter/keys` | Add a temporary key and return refreshed model choices |

Queued writes return 202 and a `job_id`. See [request sequences](../workflows/sequence-diagrams.md) and [configuration](../deployment/deployment-guide.md) for prerequisites.
