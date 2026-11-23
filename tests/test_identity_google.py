from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest

from identity.google import GoogleOidc
from identity.oidc import OidcAuthorization
from identity.service import InvalidCredential


def test_google_code_exchange_uses_configured_audience_and_pkce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    google = GoogleOidc(
        "client-id", "client-secret", "https://app.test/auth/google/callback"
    )
    url = urlsplit(
        google.authorization_url(OidcAuthorization("state", "nonce", "challenge"))
    )
    assert url.hostname == "accounts.google.com"
    query = parse_qs(url.query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["nonce"] == ["nonce"]
    assert "client-secret" not in url.query

    session = MagicMock()
    session.__enter__.return_value = session
    session.post.return_value.status_code = 200
    session.post.return_value.json.return_value = {"id_token": "signed-token"}
    verify = MagicMock(
        return_value={
            "sub": "subject",
            "nonce": "nonce",
            "email": "u@example.com",
            "email_verified": False,
        }
    )
    monkeypatch.setattr("identity.google.requests.Session", lambda: session)
    monkeypatch.setattr("identity.google.id_token.verify_oauth2_token", verify)
    claims = google.exchange("auth-code", "verifier")
    assert claims.subject == "subject"
    assert not claims.email_verified
    assert session.post.call_args.kwargs["data"]["code_verifier"] == "verifier"
    assert not session.post.call_args.kwargs["allow_redirects"]
    assert verify.call_args.args[::2] == ("signed-token", "client-id")
    verify.side_effect = ValueError("sensitive upstream diagnostics")
    with pytest.raises(InvalidCredential, match="Google sign-in verification failed"):
        google.exchange("auth-code", "verifier")
