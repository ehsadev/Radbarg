from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import MagicMock, create_autospec
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from administration.http import create_administration_router
from administration.service import (
    AccountNotFound,
    AccountSummary,
    AdminAction,
    AdministrationService,
    AdministrationStore,
    GrantNotFound,
    SupportStatus,
)
from documents.http import request_owner
from entitlements import AccessGrant, GrantKind, QuotaLimits


@pytest.fixture
def actors() -> tuple[UUID, UUID, UUID, FastAPI, TestClient, AdministrationService]:
    owner_id, recipient_id, grant_id = uuid4(), uuid4(), uuid4()
    service = create_autospec(AdministrationService, instance=True)
    service.lookup_account.return_value = AccountSummary(
        recipient_id, datetime(2025, 1, 1, tzinfo=UTC), SupportStatus.NORMAL
    )
    service.issue_grant.return_value = grant_id
    issued = AccessGrant(
        GrantKind.GIFT,
        str(owner_id),
        str(recipient_id),
        "secret reason",
        datetime.now(UTC),
        datetime.now(UTC) + timedelta(days=2),
        QuotaLimits({"pages": 4}),
    )
    service.revoke_grant.return_value = issued
    app = FastAPI()
    app.include_router(
        create_administration_router(
            service,
            lambda actor: (
                frozenset(
                    {
                        AdminAction.LOOKUP_ACCOUNT,
                        AdminAction.ISSUE_GRANT,
                        AdminAction.REVOKE_GRANT,
                        AdminAction.SET_SUPPORT_STATUS,
                    }
                )
                if actor == owner_id
                else frozenset()
            ),
        )
    )
    app.dependency_overrides[request_owner] = lambda: owner_id
    return owner_id, recipient_id, grant_id, app, TestClient(app), service


def test_admin_routes_use_session_principal_and_redact_grant_reason(
    actors: tuple[UUID, UUID, UUID, FastAPI, TestClient, AdministrationService],
) -> None:
    owner_id, recipient_id, grant_id, _app, client, service = actors
    try:
        lookup = client.get(f"/admin/accounts/{recipient_id}")
        assert lookup.status_code == 200
        assert lookup.json()["account_id"] == str(recipient_id)

        now = datetime.now(UTC)
        issued = client.post(
            "/admin/grants",
            json={
                "recipient_id": str(recipient_id),
                "kind": "gift",
                "reason": "private support details",
                "starts_at": now.isoformat(),
                "expires_at": (now + timedelta(days=2)).isoformat(),
                "limits": {"pages": 4},
            },
        )
        assert issued.status_code == 201
        assert issued.json()["grant_id"] == str(grant_id)
        assert "reason" not in issued.text
        issue_mock = cast(MagicMock, service.issue_grant)
        issue_mock.assert_called_once()
        assert issue_mock.call_args.args[0].account_id == owner_id

        revoked = client.post(f"/admin/grants/{grant_id}/revoke")
        assert revoked.status_code == 200
        assert revoked.json()["recipient_id"] == str(recipient_id)
        assert (
            client.put(
                f"/admin/accounts/{recipient_id}/support-status",
                json={"status": "review"},
            ).status_code
            == 204
        )
    finally:
        client.close()


def test_admin_routes_reject_untrusted_permissions_and_bad_grants(
    actors: tuple[UUID, UUID, UUID, FastAPI, TestClient, AdministrationService],
) -> None:
    owner_id, recipient_id, _grant_id, _app, client, service = actors
    try:
        denied_app = FastAPI()
        denied_store = create_autospec(AdministrationStore, instance=True)
        denied_app.include_router(
            create_administration_router(
                AdministrationService(denied_store), lambda _: frozenset()
            )
        )
        denied_app.dependency_overrides[request_owner] = lambda: owner_id
        with TestClient(denied_app) as denied_client:
            denied = denied_client.get(f"/admin/accounts/{recipient_id}")
            assert denied.status_code == 403
        denied_store.transaction.assert_not_called()
        bad_quota = client.post(
            "/admin/grants",
            json={
                "recipient_id": str(recipient_id),
                "kind": "gift",
                "reason": "test",
                "starts_at": datetime.now(UTC).isoformat(),
                "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                "limits": {"pages": -1},
            },
        )
        assert bad_quota.status_code == 422
        extra_permission = client.post(
            "/admin/grants",
            json={
                "recipient_id": str(recipient_id),
                "kind": "gift",
                "reason": "test",
                "starts_at": datetime.now(UTC).isoformat(),
                "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                "limits": {"pages": 1},
                "permissions": ["grant.issue"],
            },
        )
        assert extra_permission.status_code == 422
    finally:
        client.close()


def test_admin_service_not_found_errors_map_to_http_404() -> None:
    owner_id, service = uuid4(), create_autospec(AdministrationService, instance=True)
    service.lookup_account.side_effect = AccountNotFound("private id")
    service.revoke_grant.side_effect = GrantNotFound("private id")
    app = FastAPI()
    app.include_router(
        create_administration_router(service, lambda _: frozenset(AdminAction))
    )
    app.dependency_overrides[request_owner] = lambda: owner_id
    with TestClient(app) as client:
        assert client.get(f"/admin/accounts/{uuid4()}").status_code == 404
        assert client.post(f"/admin/grants/{uuid4()}/revoke").status_code == 404
