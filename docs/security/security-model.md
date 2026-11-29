# Security model

The trust boundary depends on the entry point. The demo binds to loopback and validates browser origin. Local FastAPI mode resolves one configured owner for all calls. Account mode authenticates each request and derives ownership server-side.

```mermaid
flowchart LR
  subgraph Client[Untrusted client and content]
    Browser[Browser or API client]
    PDF[User-supplied PDF]
  end
  subgraph Server[Persistent application]
    Auth[Session and Origin checks]
    Owner[Owner and entitlement checks]
    Worker[Bounded PDF and OCR processing]
    Evidence[Bounded excerpts and citation validation]
    PG[(Authoritative PostgreSQL)]
    Q[(Derived Qdrant index)]
  end
  subgraph ThirdParty[External services]
    OAuth[Google and SMTP]
    Model[Configured model provider]
  end
  Browser -->|Cookie or bearer token| Auth
  PDF -->|Upload| Auth
  Auth --> PG
  Auth <-->|Sign-in flows| OAuth
  Auth --> Owner
  Owner -->|Registered document| Worker
  Owner --> PG
  Worker --> Q
  Owner --> Evidence
  Evidence -->|Eligible passages| Q
  Evidence <-->|Context and structured output| Model
```

- **Identity.** Browser sessions use Secure, HttpOnly, SameSite cookies. PostgreSQL stores token digests; email redemption is expiring and single-use. Google sign-in checks browser-bound state, PKCE and nonce. Linking binds proof to the initiating account. Auth responses use no-store headers. See [identity source](../../src/identity).
- **Authorization.** Document and conversation reads use the resolved owner. Cookie-authenticated mutations require the exact configured HTTPS Origin. PostgreSQL controls ready revisions before Qdrant search and eligible hits are checked afterward. Admin routes check permissions from server configuration and write typed audit events. See [request owner](../../src/documents/http.py) and [admin service](../../src/administration/service.py).
- **Data handling.** PDFs and extracted passages are untrusted. Server-side validation binds cited IDs to selected source excerpts. Configured generation can transmit questions, bounded history and excerpts. With demo online embeddings, extracted chunks and query text cross the provider boundary. See [answers](../../src/answers/application.py) and [integrations](../architecture/integrations.md).
- **Secrets.** Keep environment credentials untracked. Personal provider settings are Fernet-encrypted and read back in redacted form. Demo OpenRouter keys are held in server memory; configured origins restrict saved personal endpoints, and the deployed factory supplies no personal outbound transport. Keep sign-in callback query strings out of proxy access logs.
- **Release boundary.** Compose publishes the API on loopback and supplies development defaults. Production TLS termination, operational controls and live integration acceptance are **Not verified in the current repository.** See the [release checklist](../milestones/06-delivery-plan.md).
