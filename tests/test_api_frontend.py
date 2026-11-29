from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.frontend import mount_frontend


def test_root_redirects_to_account_ui_and_account_assets_are_same_origin() -> None:
    app = FastAPI()
    mount_frontend(app)
    client = TestClient(app)

    root = client.get("/", follow_redirects=False)
    assert root.status_code == 307
    assert root.headers["location"] == "/app/account/"
    assert root.headers["cache-control"] == "no-store"

    account = client.get("/app/account/")
    assert account.status_code == 200
    assert 'lang="fa" dir="rtl"' in account.text
    assert account.headers["content-security-policy"].find("script-src 'self'") >= 0
    assert account.headers["x-content-type-options"] == "nosniff"
    assert 'href="/app/account/account.css"' in account.text
    assert 'src="/app/account/account.js"' in account.text

    workspace = client.get("/app/workspace/")
    assert workspace.status_code == 200
    assert 'href="workspace.css"' in workspace.text
    assert 'src="workspace.js"' in workspace.text
    assert client.get("/app/workspace/workspace.css").status_code == 200
    assert client.get("/app/workspace/workspace.js").status_code == 200
    assert client.get("/app/logo.svg").status_code == 200
