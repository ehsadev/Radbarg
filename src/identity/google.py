"""Google authorization-code exchange and verified OIDC claims."""

from dataclasses import dataclass, field
from functools import partial
from urllib.parse import urlencode

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import id_token

from identity.oidc import OidcAuthorization, ValidatedOidcClaims
from identity.service import InvalidCredential


@dataclass(frozen=True)
class GoogleOidc:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str

    def authorization_url(self, authorization: OidcAuthorization) -> str:
        query = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": "openid email",
                "state": authorization.state,
                "nonce": authorization.nonce,
                "code_challenge": authorization.code_challenge,
                "code_challenge_method": authorization.code_challenge_method,
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{query}"

    def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
        try:
            with requests.Session() as session:
                response = session.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "redirect_uri": self.redirect_uri,
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": code_verifier,
                    },
                    timeout=10,
                    allow_redirects=False,
                )
                if response.status_code != 200:
                    raise InvalidCredential("Google code exchange failed")
                token = response.json()["id_token"]
                if not isinstance(token, str) or not token:
                    raise InvalidCredential("Invalid Google ID token")
                claims: dict[str, object] = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
                    token, partial(Request(session), timeout=10), self.client_id
                )
        except (
            KeyError,
            TypeError,
            ValueError,
            requests.RequestException,
            GoogleAuthError,
        ):
            raise InvalidCredential("Google sign-in verification failed") from None

        subject, nonce = claims.get("sub"), claims.get("nonce")
        if not isinstance(subject, str) or not isinstance(nonce, str):
            raise InvalidCredential("Invalid Google identity claims")
        email = claims.get("email")
        return ValidatedOidcClaims(
            subject,
            nonce,
            email if isinstance(email, str) else None,
            isinstance(email, str) and claims.get("email_verified") is True,
        )
