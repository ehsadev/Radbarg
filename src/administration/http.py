"""HTTP adapter for permission-checked administration operations."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from administration.service import (
    AccountNotFound,
    AdminAction,
    AdministrationService,
    AdminPrincipal,
    GrantNotFound,
    SupportStatus,
)
from documents.http import RequestOwner
from entitlements import AccessGrant, GrantKind, QuotaLimits

PermissionsResolver = Callable[[UUID], frozenset[AdminAction]]
QuotaValues = Annotated[dict[str, Annotated[int, Field(ge=0)]], Field(max_length=32)]


class IssueGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_id: UUID
    kind: GrantKind
    reason: str = Field(min_length=1, max_length=500)
    starts_at: datetime
    expires_at: datetime
    limits: QuotaValues

    @field_validator("reason")
    @classmethod
    def reason_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reason is required")
        return value

    @field_validator("limits")
    @classmethod
    def quota_names_are_valid(cls, value: dict[str, int]) -> dict[str, int]:
        if any(not name.strip() or len(name) > 64 for name in value):
            raise ValueError("quota names must be nonempty and at most 64 characters")
        return value

    @model_validator(mode="after")
    def validate_window(self) -> "IssueGrantRequest":
        for value in (self.starts_at, self.expires_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("grant dates must include a timezone")
        if self.expires_at <= self.starts_at:
            raise ValueError("grant expiry must follow its start")
        return self


class SupportStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SupportStatus


class AccountSummaryResponse(BaseModel):
    account_id: UUID
    created_at: datetime
    support_status: SupportStatus


class GrantResponse(BaseModel):
    grant_id: UUID
    recipient_id: UUID
    kind: GrantKind
    expires_at: datetime
    revoked_at: datetime | None = None


def create_administration_router(
    service: AdministrationService, resolve_permissions: PermissionsResolver
) -> APIRouter:
    """Create routes backed by session ownership and trusted server permissions."""
    router = APIRouter(prefix="/admin", tags=["administration"])

    def principal(account_id: RequestOwner) -> AdminPrincipal:
        return AdminPrincipal(account_id, resolve_permissions(account_id))

    @router.get("/accounts/{account_id}", response_model=AccountSummaryResponse)
    def lookup_account(
        account_id: UUID, owner_id: RequestOwner
    ) -> AccountSummaryResponse:
        try:
            summary = service.lookup_account(
                principal(owner_id), account_id, at=datetime.now(UTC)
            )
        except PermissionError as error:
            raise HTTPException(
                status_code=403, detail="Admin permission required"
            ) from error
        except AccountNotFound as error:
            raise HTTPException(status_code=404, detail="Account not found") from error
        return AccountSummaryResponse(
            account_id=summary.account_id,
            created_at=summary.created_at,
            support_status=summary.support_status,
        )

    @router.post(
        "/grants", response_model=GrantResponse, status_code=status.HTTP_201_CREATED
    )
    def issue_grant(body: IssueGrantRequest, owner_id: RequestOwner) -> GrantResponse:
        grant = AccessGrant(
            kind=body.kind,
            issuer_id=str(owner_id),
            recipient_id=str(body.recipient_id),
            reason=body.reason,
            starts_at=body.starts_at,
            expires_at=body.expires_at,
            limits=QuotaLimits(body.limits),
        )
        try:
            grant_id = service.issue_grant(
                principal(owner_id), grant, at=datetime.now(UTC)
            )
        except PermissionError as error:
            raise HTTPException(
                status_code=403, detail="Admin permission required"
            ) from error
        except AccountNotFound as error:
            raise HTTPException(status_code=404, detail="Account not found") from error
        return GrantResponse(
            grant_id=grant_id,
            recipient_id=body.recipient_id,
            kind=body.kind,
            expires_at=body.expires_at,
        )

    @router.post("/grants/{grant_id}/revoke", response_model=GrantResponse)
    def revoke_grant(grant_id: UUID, owner_id: RequestOwner) -> GrantResponse:
        try:
            grant = service.revoke_grant(
                principal(owner_id), grant_id, at=datetime.now(UTC)
            )
        except PermissionError as error:
            raise HTTPException(
                status_code=403, detail="Admin permission required"
            ) from error
        except GrantNotFound as error:
            raise HTTPException(status_code=404, detail="Grant not found") from error
        return GrantResponse(
            grant_id=grant_id,
            recipient_id=UUID(grant.recipient_id),
            kind=grant.kind,
            expires_at=grant.expires_at,
            revoked_at=grant.revoked_at,
        )

    @router.put(
        "/accounts/{account_id}/support-status", status_code=status.HTTP_204_NO_CONTENT
    )
    def set_support_status(
        account_id: UUID, body: SupportStatusRequest, owner_id: RequestOwner
    ) -> None:
        try:
            service.set_support_status(
                principal(owner_id), account_id, body.status, at=datetime.now(UTC)
            )
        except PermissionError as error:
            raise HTTPException(
                status_code=403, detail="Admin permission required"
            ) from error
        except AccountNotFound as error:
            raise HTTPException(status_code=404, detail="Account not found") from error

    return router
