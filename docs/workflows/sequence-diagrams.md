# Request and worker sequences

## Upload and asynchronous indexing

```mermaid
sequenceDiagram
  actor Client
  participant API as Document API
  participant Files as PDF volume
  participant PG as PostgreSQL
  participant Worker
  participant Q as Qdrant
  Client->>API: POST /documents with multipart PDF
  API->>API: Resolve owner and validate upload
  API->>Files: Stage and hash bytes
  API->>PG: Register document and first job
  API-->>Client: 202 with ID and status
  Worker->>PG: Claim leased job
  Worker->>Files: Read original PDF
  Worker->>Worker: Extract, optionally OCR, chunk, embed
  Worker->>Q: Upsert revision points
  Worker->>PG: Publish ready revision
  Client->>API: GET /documents/{document_id}
  API->>PG: Read owned document
  API-->>Client: Current status
```

This shows a new upload that succeeds. Duplicates return the existing status. Worker failure may lead to retry or failed state. The browser polls document status; it does not wait on the upload connection for indexing.

## Persistent conversation turn

```mermaid
sequenceDiagram
  actor Client
  participant API as Conversation API
  participant PG as PostgreSQL
  participant Q as Qdrant
  participant Model as Configured provider
  Client->>API: POST conversation message
  API->>PG: Confirm owner and load prior context
  opt Hosted account mode
    API->>PG: Resolve entitlement and reserve usage
  end
  API->>PG: Load ready document revisions
  API->>Q: Search with owner and revision filters
  API->>PG: Recheck hit eligibility
  opt Evidence available
    API->>Model: Generate with bounded context
    Model-->>API: Structured answer and source IDs
  end
  API->>API: Validate output and resolve citations
  API->>PG: Persist turn and citation snapshots
  API-->>Client: User and assistant messages
```

The answer call completes on the request path. The source is [conversation service](../../src/conversations/service.py), [persistent answerer](../../src/conversations/answering.py), and [account answerer](../../src/conversations/account_answering.py).

## Browser Google sign-in

```mermaid
sequenceDiagram
  actor Browser
  participant API as Auth routes
  participant PG as Identity store
  participant Google
  Browser->>API: POST /auth/google
  API->>PG: Save challenge and PKCE verifier
  API-->>Browser: Authorization URL and flow cookies
  Browser->>Google: Authorize
  Google-->>Browser: Redirect with code and state
  Browser->>API: GET /auth/google/callback
  API->>PG: Consume browser-bound challenge
  API->>Google: Exchange code and validate claims
  API->>PG: Resolve account and save session digest
  API-->>Browser: Secure session cookie
```

Email sign-in instead sends a single-use challenge by SMTP and redeems it through the browser. See [auth routes](../../src/identity/http.py), [security](../security/security-model.md), and [API reference](../api/api-reference.md).
