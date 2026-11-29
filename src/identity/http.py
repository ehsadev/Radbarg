"""Browser authentication HTTP boundary for identity use cases."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from identity.oidc import OidcAuthorization, OidcChallengeFlow, OidcCodeExchanger
from identity.service import IdentityConflict, IdentityService, InvalidCredential

SESSION_COOKIE = "radbarg_session"
OIDC_BROWSER_COOKIE = "radbarg_oidc_browser"
OIDC_FLOW_COOKIE = "radbarg_oidc_flow"
_REDEEM_HTML = """<!doctype html><html><head><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>Sign in</title></head><body><main><h1>Sign in</h1><p>Confirm to use this one-time sign-in link.</p><button id="confirm" type="button">Continue</button><p id="result" role="status"></p><a id="workspace" href="/app/workspace/" hidden>Open your workspace</a><script>const p=new URLSearchParams(location.hash.slice(1));const token=p.get('token');const mode=p.get('mode');history.replaceState(null,'',location.pathname);const b=document.querySelector('#confirm');b.disabled=!token;b.addEventListener('click',async()=>{b.disabled=true;const path=mode==='link'?'/auth/link/redeem':'/auth/redeem';const r=await fetch(path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({token})});document.querySelector('#result').textContent=r.ok?(mode==='link'?'Email linked.':'Signed in.'):'This link is invalid, expired, or requires the initiating account to remain signed in.';if(r.ok){document.querySelector('#workspace').hidden=false;}});</script></main></body></html>"""
_REDEEM_SCRIPT = _REDEEM_HTML.split("<script>", 1)[1].split("</script>", 1)[0]
_AUTH_HTML = """<!doctype html><html><head><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>Radbarg sign in</title></head><body><main><h1>Sign in</h1><form id="email"><label>Email <input name="email" type="email" required maxlength="320"></label><button type="submit">Email me a sign-in link</button></form><button id="google" type="button">Continue with Google</button><p id="result" role="status"></p><script>const result=document.querySelector('#result');document.querySelector('#email').addEventListener('submit',async e=>{e.preventDefault();const email=new FormData(e.currentTarget).get('email');const r=await fetch('/auth/email',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({email})});result.textContent=r.ok?'If the address can sign in, a link will be sent.':'Unable to request a link.';});document.querySelector('#google').addEventListener('click',async()=>{const r=await fetch('/auth/google',{method:'POST'});if(r.ok){location.assign((await r.json()).authorization_url);}else{result.textContent='Unable to start Google sign-in.';}});</script></main></body></html>"""
_AUTH_SCRIPT = _AUTH_HTML.split("<script>", 1)[1].split("</script>", 1)[0]


def _script_hash(script: str) -> str:
    return (
        "'sha256-"
        + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        + "'"
    )


_SCRIPT_HASHES = " ".join((_script_hash(_REDEEM_SCRIPT), _script_hash(_AUTH_SCRIPT)))


class EmailSender(Protocol):
    def send_sign_in_link(self, email: str, redemption_url: str) -> None: ...


class OidcAuthorizationUrl(Protocol):
    def __call__(self, authorization: OidcAuthorization, /) -> str: ...


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)


class RedemptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=256)


def create_identity_router(
    service: IdentityService,
    oidc_flow: OidcChallengeFlow,
    oidc_exchanger: OidcCodeExchanger,
    email_sender: EmailSender,
    authorization_url: OidcAuthorizationUrl,
    *,
    origin: str,
    secure_cookies: bool = True,
) -> APIRouter:
    """Build browser routes; callers mount the router in their app factory."""
    from urllib.parse import urlsplit

    parsed_origin = urlsplit(origin)
    if (
        parsed_origin.scheme != "https"
        or not parsed_origin.netloc
        or parsed_origin.path
        or parsed_origin.query
        or parsed_origin.fragment
        or parsed_origin.username
        or parsed_origin.password
    ):
        raise ValueError("secure browser authentication requires an HTTPS origin")
    router = APIRouter(prefix="/auth", tags=["authentication"])

    def check_origin(request: Request) -> None:
        if request.headers.get("origin") != origin:
            raise HTTPException(status_code=403, detail="invalid request origin")

    def issue_session(response: Response, account_id: UUID) -> None:
        token = service.create_session(account_id, datetime.now(UTC))
        response.set_cookie(
            SESSION_COOKIE,
            token,
            httponly=True,
            secure=secure_cookies,
            samesite="lax",
            path="/",
            max_age=86400,
        )

    def _set_oidc_cookies(
        response: Response, browser_binding: str, flow_context: str
    ) -> None:
        for key, value in (
            (OIDC_BROWSER_COOKIE, browser_binding),
            (OIDC_FLOW_COOKIE, flow_context),
        ):
            response.set_cookie(
                key,
                value,
                httponly=True,
                secure=secure_cookies,
                samesite="lax",
                path="/auth/google/callback",
                max_age=600,
            )

    @router.post("/email", status_code=202)
    def request_email_link(payload: EmailRequest, request: Request) -> dict[str, str]:
        check_origin(request)
        try:
            token = service.issue_email_challenge(payload.email, datetime.now(UTC))
        except ValueError:
            # Keep the response indistinguishable from a valid address request.
            return {"status": "accepted"}
        link = f"{origin}/auth/redeem#token={token}"
        email_sender.send_sign_in_link(payload.email, link)
        return {"status": "accepted"}

    def signed_in_account(request: Request) -> UUID:
        token = request.cookies.get(SESSION_COOKIE)
        account_id = (
            service.resolve_session(token, datetime.now(UTC)) if token else None
        )
        if account_id is None:
            raise HTTPException(status_code=401, detail="authentication required")
        return account_id

    @router.get("/session")
    def session_status(request: Request, response: Response) -> dict[str, str | bool]:
        """Expose only the current account ID; the session token stays HttpOnly."""
        response.headers.update(no_store_headers())
        token = request.cookies.get(SESSION_COOKIE)
        account_id = (
            service.resolve_session(token, datetime.now(UTC)) if token else None
        )
        if account_id is None:
            return {"authenticated": False}
        return {"authenticated": True, "account_id": str(account_id)}

    @router.post("/email/link", status_code=202)
    def request_email_linking(
        payload: EmailRequest, request: Request
    ) -> dict[str, str]:
        check_origin(request)
        account_id = signed_in_account(request)
        try:
            token = service.issue_email_link_challenge(
                account_id, payload.email, datetime.now(UTC)
            )
        except ValueError:
            return {"status": "accepted"}
        link = f"{origin}/auth/redeem#token={token}&mode=link"
        email_sender.send_sign_in_link(payload.email, link)
        return {"status": "accepted"}

    @router.get("", response_class=HTMLResponse)
    def login_page() -> HTMLResponse:
        return protected_response(_AUTH_HTML)

    @router.get("/redeem", response_class=HTMLResponse)
    def redemption_page() -> HTMLResponse:
        return protected_response(_REDEEM_HTML)

    @router.post("/redeem")
    def redeem(
        payload: RedemptionRequest, request: Request, response: Response
    ) -> dict[str, str]:
        check_origin(request)
        try:
            account_id = service.complete_email_sign_in(
                payload.token, datetime.now(UTC)
            )
        except InvalidCredential as exc:
            raise HTTPException(
                status_code=400, detail="invalid or expired link"
            ) from exc
        issue_session(response, account_id)
        response.headers.update(no_store_headers())
        return {"status": "authenticated"}

    @router.post("/link/redeem")
    def redeem_email_link(
        payload: RedemptionRequest, request: Request, response: Response
    ) -> dict[str, str]:
        check_origin(request)
        account_id = signed_in_account(request)
        try:
            service.complete_email_link(payload.token, account_id, datetime.now(UTC))
        except InvalidCredential as exc:
            raise HTTPException(
                status_code=400, detail="invalid or expired link"
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=409, detail="email cannot be linked"
            ) from exc
        response.headers.update(no_store_headers())
        return {"status": "linked"}

    @router.post("/google")
    def begin_google(response: Response, request: Request) -> dict[str, str]:
        check_origin(request)
        browser_binding = request.cookies.get(OIDC_BROWSER_COOKIE)
        if not browser_binding:
            browser_binding = secrets.token_urlsafe(32)
        auth = oidc_flow.begin(f"google-sign-in:{browser_binding}", datetime.now(UTC))
        _set_oidc_cookies(response, browser_binding, "sign-in")
        url = authorization_url(auth)
        response.headers.update(no_store_headers())
        return {"authorization_url": url}

    @router.post("/google/link")
    def begin_google_link(response: Response, request: Request) -> dict[str, str]:
        check_origin(request)
        session_token = request.cookies.get(SESSION_COOKIE)
        account_id = signed_in_account(request)
        if session_token is None:
            raise HTTPException(status_code=401, detail="authentication required")
        browser_binding = request.cookies.get(OIDC_BROWSER_COOKIE)
        if not browser_binding:
            browser_binding = secrets.token_urlsafe(32)
        session_digest = hashlib.sha256(session_token.encode()).hexdigest()
        binding = f"google-link:{browser_binding}:{account_id}:{session_digest}"
        auth = oidc_flow.begin(binding, datetime.now(UTC))
        _set_oidc_cookies(
            response,
            browser_binding,
            f"link:{account_id}:{session_digest}",
        )
        response.headers.update(no_store_headers())
        return {"authorization_url": authorization_url(auth)}

    @router.get("/google/callback")
    def google_callback(
        code: str, state: str, request: Request, response: Response
    ) -> dict[str, str]:
        browser_binding = request.cookies.get(OIDC_BROWSER_COOKIE)
        flow_context = request.cookies.get(OIDC_FLOW_COOKIE)
        if not browser_binding or not flow_context:
            raise HTTPException(status_code=400, detail="invalid or expired sign-in")
        try:
            if flow_context == "sign-in":
                binding = f"google-sign-in:{browser_binding}"
                claims = oidc_flow.complete(
                    code, state, binding, datetime.now(UTC), oidc_exchanger
                )
                account_id = service.sign_in_external(
                    "google",
                    claims.subject,
                    datetime.now(UTC),
                    email=claims.email,
                    email_verified=claims.email_verified,
                )
                issue_session(response, account_id)
                outcome = "authenticated"
            elif flow_context.startswith("link:"):
                _, expected_account, expected_digest = flow_context.split(":", 2)
                session_token = request.cookies.get(SESSION_COOKIE)
                account_id = signed_in_account(request)
                actual_digest = (
                    hashlib.sha256(session_token.encode()).hexdigest()
                    if session_token
                    else ""
                )
                if str(account_id) != expected_account or not secrets.compare_digest(
                    actual_digest, expected_digest
                ):
                    raise HTTPException(
                        status_code=403, detail="linking account changed"
                    )
                binding = f"google-link:{browser_binding}:{account_id}:{actual_digest}"
                claims = oidc_flow.complete(
                    code, state, binding, datetime.now(UTC), oidc_exchanger
                )
                service.link_verified_identity(
                    account_id,
                    "google",
                    claims.subject,
                    email=claims.email,
                    email_verified=claims.email_verified,
                )
                outcome = "linked"
            else:
                raise InvalidCredential("invalid OIDC flow context")
        except (InvalidCredential, IdentityConflict, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="invalid or expired sign-in"
            ) from exc
        response.delete_cookie(OIDC_BROWSER_COOKIE, path="/auth/google/callback")
        response.delete_cookie(OIDC_FLOW_COOKIE, path="/auth/google/callback")
        response.headers.update(no_store_headers())
        if "text/html" in request.headers.get("accept", ""):
            response.status_code = 303
            response.headers["Location"] = "/app/workspace/"
        return {"status": outcome}

    @router.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        check_origin(request)
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            service.revoke_session(token, datetime.now(UTC))
        response.delete_cookie(
            SESSION_COOKIE,
            path="/",
            secure=secure_cookies,
            httponly=True,
            samesite="lax",
        )
        response.headers.update(no_store_headers())
        response.status_code = 204
        return response

    return router


def no_store_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": f"default-src 'none'; script-src {_SCRIPT_HASHES}; connect-src 'self'; style-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
    }


def protected_response(content: str) -> HTMLResponse:
    return HTMLResponse(content, headers=no_store_headers())
