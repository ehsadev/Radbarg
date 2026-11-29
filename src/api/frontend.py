"""Static account UI mounted beside the authenticated API routes."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

STATIC_ROOT = Path(__file__).parents[1] / "demo" / "static"


def mount_frontend(app: FastAPI) -> None:
    """Serve the account workspace on the API origin for cookie auth and CSRF."""

    @app.middleware("http")
    async def static_ui_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/app"):
            response.headers.update(
                {
                    "Cache-Control": "no-store",
                    "Content-Security-Policy": (
                        "default-src 'self'; script-src 'self'; style-src 'self'; "
                        "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
                        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
                    ),
                    "Referrer-Policy": "no-referrer",
                    "X-Content-Type-Options": "nosniff",
                }
            )
        return response

    app.add_api_route(
        "/",
        lambda: RedirectResponse("/app/account/", status_code=307),
        include_in_schema=False,
    )
    app.add_api_route(
        "/app/",
        lambda: RedirectResponse("/app/account/", status_code=307),
        include_in_schema=False,
    )
    app.mount(
        "/app/account",
        StaticFiles(directory=STATIC_ROOT / "account", html=True),
        name="account-ui",
    )
    app.mount(
        "/app/workspace",
        StaticFiles(directory=STATIC_ROOT / "workspace", html=True),
        name="workspace-ui",
    )

    @app.get("/app/logo.svg", include_in_schema=False)
    def logo() -> FileResponse:
        return FileResponse(STATIC_ROOT / "logo.svg", media_type="image/svg+xml")
