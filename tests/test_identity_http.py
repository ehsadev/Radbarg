from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_identity import MemoryIdentityStore

from identity.http import (
    OIDC_BROWSER_COOKIE,
    OIDC_FLOW_COOKIE,
    SESSION_COOKIE,
    create_identity_router,
)
from identity.oidc import (
    OidcAuthorization,
    OidcChallenge,
    OidcChallengeFlow,
    ValidatedOidcClaims,
)
from identity.service import IdentityService


class MemoryOidcStore:
    def __init__(self) -> None:
        self.challenges: dict[str, OidcChallenge] = {}

    def add_oidc_challenge(self, challenge: OidcChallenge) -> None:
        self.challenges[challenge.state_digest] = challenge

    def consume_oidc_challenge(
        self, state_digest: str, browser_digest: str, now: datetime
    ) -> OidcChallenge | None:
        challenge = self.challenges.get(state_digest)
        if (
            challenge is None
            or challenge.browser_digest != browser_digest
            or challenge.expires_at <= now
        ):
            return None
        del self.challenges[state_digest]
        return challenge


class FakeEmail:
    def __init__(self) -> None:
        self.links: list[tuple[str, str]] = []

    def send_sign_in_link(self, email: str, redemption_url: str) -> None:
        self.links.append((email, redemption_url))


class FakeExchanger:
    def __init__(self) -> None:
        self.claims: ValidatedOidcClaims | None = None

    def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
        assert code == "auth-code"
        assert code_verifier
        assert self.claims is not None
        return self.claims


class FakeAuthorizationUrl:
    def __init__(self, authorizations: list[OidcAuthorization]) -> None:
        self.authorizations = authorizations

    def __call__(self, auth: OidcAuthorization) -> str:
        self.authorizations.append(auth)
        return "https://accounts.example/authorize?state=" + auth.state


def build_app() -> tuple[
    TestClient,
    MemoryIdentityStore,
    FakeEmail,
    FakeExchanger,
    list[OidcAuthorization],
]:
    store = MemoryIdentityStore()
    email = FakeEmail()
    exchanger = FakeExchanger()
    flow = OidcChallengeFlow(MemoryOidcStore())
    authorizations: list[OidcAuthorization] = []

    app = FastAPI()
    app.include_router(
        create_identity_router(
            IdentityService(store),
            flow,
            exchanger,
            email,
            FakeAuthorizationUrl(authorizations),
            origin="https://radbarg.example",
        )
    )
    return TestClient(app), store, email, exchanger, authorizations


def test_email_redeem_requires_origin_and_sets_httponly_session_cookie() -> None:
    client, store, mailer, _, _ = build_app()
    denied = client.post(
        "/auth/email",
        json={"email": "user@example.com"},
        headers={"origin": "https://evil.example"},
    )
    assert denied.status_code == 403
    sent = client.post(
        "/auth/email",
        json={"email": "user@example.com"},
        headers={"origin": "https://radbarg.example"},
    )
    assert sent.status_code == 202
    redemption = urlsplit(mailer.links[0][1])
    assert redemption.query == ""
    token = parse_qs(redemption.fragment)["token"][0]
    page = client.get("/auth/redeem#token=" + token)
    assert page.status_code == 200
    assert "Confirm to use" in page.text
    assert "no-store" in page.headers["cache-control"]
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "Content-Security-Policy" in page.headers
    response = client.post(
        "/auth/redeem",
        json={"token": token},
        headers={"origin": "https://radbarg.example"},
    )
    assert response.status_code == 200
    cookie = response.cookies[SESSION_COOKIE]
    assert cookie and response.headers["set-cookie"].lower().find("httponly") >= 0
    assert store.sessions
    replay = client.post(
        "/auth/redeem",
        json={"token": token},
        headers={"origin": "https://radbarg.example"},
    )
    assert replay.status_code == 400


def test_email_linking_requires_original_active_account_session() -> None:
    client, store, mailer, _, _ = build_app()
    headers = {"origin": "https://radbarg.example"}
    client.post("/auth/email", json={"email": "first@example.com"}, headers=headers)
    sign_in_token = parse_qs(urlsplit(mailer.links[-1][1]).fragment)["token"][0]
    signed_in = client.post(
        "/auth/redeem", json={"token": sign_in_token}, headers=headers
    )
    assert signed_in.status_code == 200
    session = signed_in.cookies[SESSION_COOKIE]
    session_headers = {**headers, "cookie": f"{SESSION_COOKIE}={session}"}
    link_request = client.post(
        "/auth/email/link",
        json={"email": "second@example.com"},
        headers=session_headers,
    )
    assert link_request.status_code == 202
    link_fragment = parse_qs(urlsplit(mailer.links[-1][1]).fragment)
    assert link_fragment["mode"] == ["link"]
    link_token = link_fragment["token"][0]

    client.cookies.delete(SESSION_COOKIE)
    unauthenticated = client.post(
        "/auth/link/redeem", json={"token": link_token}, headers=headers
    )
    assert unauthenticated.status_code == 401
    linked = client.post(
        "/auth/link/redeem",
        json={"token": link_token},
        headers=session_headers,
    )
    assert linked.status_code == 200
    linked_identity = store.find_external_identity("email", "second@example.com")
    assert linked_identity is not None
    assert linked_identity.account_id == next(iter(store.accounts))


def test_login_entry_is_fixed_same_origin_page() -> None:
    client, _, _, _, _ = build_app()
    response = client.get("/auth")
    assert response.status_code == 200
    assert 'type="email"' in response.text
    assert "fetch('/auth/google'" in response.text
    assert "no-store" in response.headers["cache-control"]
    assert "script-src" in response.headers["content-security-policy"]


def test_session_endpoint_reports_only_signed_in_account_and_is_not_cached() -> None:
    client, store, mailer, _, _ = build_app()
    anonymous = client.get("/auth/session")
    assert anonymous.status_code == 200
    assert anonymous.json() == {"authenticated": False}
    assert anonymous.headers["cache-control"] == "no-store"

    headers = {"origin": "https://radbarg.example"}
    client.post("/auth/email", json={"email": "user@example.com"}, headers=headers)
    token = parse_qs(urlsplit(mailer.links[-1][1]).fragment)["token"][0]
    redemption = client.post("/auth/redeem", json={"token": token}, headers=headers)
    signed_in = client.get(
        "/auth/session", cookies={SESSION_COOKIE: redemption.cookies[SESSION_COOKIE]}
    )
    assert signed_in.status_code == 200
    assert signed_in.json() == {
        "authenticated": True,
        "account_id": str(next(iter(store.accounts))),
    }
    assert signed_in.headers["cache-control"] == "no-store"


def test_oidc_callback_requires_same_browser_cookie_and_creates_session() -> None:
    client, store, _, exchanger, authorizations = build_app()
    start = client.post("/auth/google", headers={"origin": "https://radbarg.example"})
    assert start.status_code == 200
    state = start.json()["authorization_url"].split("state=", 1)[1]
    browser_cookie = start.cookies[OIDC_BROWSER_COOKIE]
    flow_cookie = start.cookies[OIDC_FLOW_COOKIE]
    exchanger.claims = ValidatedOidcClaims(
        "google-sub", authorizations[0].nonce, "g@example.com", True
    )
    # A wrong browser binding cannot consume the state or exchange the code.
    wrong = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        cookies={OIDC_BROWSER_COOKIE: "wrong", OIDC_FLOW_COOKIE: flow_cookie},
    )
    assert wrong.status_code == 400
    callback = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        cookies={
            OIDC_BROWSER_COOKIE: browser_cookie,
            OIDC_FLOW_COOKIE: flow_cookie,
        },
    )
    assert callback.status_code == 200
    assert callback.cookies[SESSION_COOKIE]
    assert store.sessions


def test_browser_oidc_callback_returns_to_account_workspace() -> None:
    client, store, _, exchanger, authorizations = build_app()
    start = client.post("/auth/google", headers={"origin": "https://radbarg.example"})
    state = start.json()["authorization_url"].split("state=", 1)[1]
    exchanger.claims = ValidatedOidcClaims(
        "browser-google-sub", authorizations[0].nonce, "browser@example.com", True
    )
    callback = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        cookies={
            OIDC_BROWSER_COOKIE: start.cookies[OIDC_BROWSER_COOKIE],
            OIDC_FLOW_COOKIE: start.cookies[OIDC_FLOW_COOKIE],
        },
        headers={"accept": "text/html"},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert callback.headers["location"] == "/app/workspace/"
    assert callback.cookies[SESSION_COOKIE]
    assert store.sessions


def test_google_link_is_account_bound_and_does_not_replace_session() -> None:
    client, store, mailer, exchanger, authorizations = build_app()
    headers = {"origin": "https://radbarg.example"}
    client.post("/auth/email", json={"email": "one@example.com"}, headers=headers)
    one_token = parse_qs(urlsplit(mailer.links[-1][1]).fragment)["token"][0]
    one_signin = client.post("/auth/redeem", json={"token": one_token}, headers=headers)
    one_session = one_signin.cookies[SESSION_COOKIE]

    client.post("/auth/email", json={"email": "two@example.com"}, headers=headers)
    two_token = parse_qs(urlsplit(mailer.links[-1][1]).fragment)["token"][0]
    two_signin = client.post("/auth/redeem", json={"token": two_token}, headers=headers)
    two_session = two_signin.cookies[SESSION_COOKIE]

    start = client.post(
        "/auth/google/link",
        headers={**headers, "cookie": f"{SESSION_COOKIE}={one_session}"},
    )
    assert start.status_code == 200
    state = start.json()["authorization_url"].split("state=", 1)[1]
    browser_cookie = start.cookies[OIDC_BROWSER_COOKIE]
    flow_cookie = start.cookies[OIDC_FLOW_COOKIE]
    exchanger.claims = ValidatedOidcClaims(
        "linked-google-sub", authorizations[-1].nonce, "one@gmail.com", True
    )

    wrong_account = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        headers={
            "cookie": (
                f"{SESSION_COOKIE}={two_session}; "
                f"{OIDC_BROWSER_COOKIE}={browser_cookie}; "
                f"{OIDC_FLOW_COOKIE}={flow_cookie}"
            )
        },
    )
    assert wrong_account.status_code == 403

    linked = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        headers={
            "cookie": (
                f"{SESSION_COOKIE}={one_session}; "
                f"{OIDC_BROWSER_COOKIE}={browser_cookie}; "
                f"{OIDC_FLOW_COOKIE}={flow_cookie}"
            )
        },
    )
    assert linked.status_code == 200
    assert linked.json() == {"status": "linked"}
    assert "radbarg_session=" not in linked.headers.get("set-cookie", "")
    identity = store.find_external_identity("google", "linked-google-sub")
    assert identity is not None
    first_email = store.find_external_identity("email", "one@example.com")
    assert first_email is not None
    assert identity.account_id == first_email.account_id


def test_google_link_rejects_replayed_callback() -> None:
    client, store, mailer, exchanger, authorizations = build_app()
    headers = {"origin": "https://radbarg.example"}
    client.post("/auth/email", json={"email": "one@example.com"}, headers=headers)
    token = parse_qs(urlsplit(mailer.links[-1][1]).fragment)["token"][0]
    session = client.post(
        "/auth/redeem", json={"token": token}, headers=headers
    ).cookies[SESSION_COOKIE]
    start = client.post(
        "/auth/google/link",
        headers={**headers, "cookie": f"{SESSION_COOKIE}={session}"},
    )
    state = start.json()["authorization_url"].split("state=", 1)[1]
    browser_cookie = start.cookies[OIDC_BROWSER_COOKIE]
    flow_cookie = start.cookies[OIDC_FLOW_COOKIE]
    exchanger.claims = ValidatedOidcClaims("linked-sub", authorizations[-1].nonce)
    callback_headers = {
        "cookie": (
            f"{SESSION_COOKIE}={session}; "
            f"{OIDC_BROWSER_COOKIE}={browser_cookie}; "
            f"{OIDC_FLOW_COOKIE}={flow_cookie}"
        )
    }
    assert (
        client.get(
            "/auth/google/callback?code=auth-code&state=" + state,
            headers=callback_headers,
        ).status_code
        == 200
    )
    replay = client.get(
        "/auth/google/callback?code=auth-code&state=" + state,
        headers=callback_headers,
    )
    assert replay.status_code == 400
    assert store.find_external_identity("google", "linked-sub") is not None


def test_router_requires_https_for_secure_browser_cookies() -> None:
    import pytest

    from identity.oidc import OidcChallengeFlow

    with pytest.raises(ValueError, match="HTTPS"):
        create_identity_router(
            IdentityService(MemoryIdentityStore()),
            OidcChallengeFlow(MemoryOidcStore()),
            FakeExchanger(),
            FakeEmail(),
            lambda auth: "https://example/",
            origin="http://example",
        )
