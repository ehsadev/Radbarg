"""Account-scoped provider settings API. Responses never include credentials."""

from json import JSONDecodeError, loads

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from documents.http import RequestOwner
from providers.settings import (
    InvalidProviderSettings,
    ProviderSettingsService,
    RedactedProviderSettings,
)


class ProviderSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint_origin: str = Field(min_length=1, max_length=512)
    model_id: str = Field(min_length=1, max_length=128)
    api_key: str = Field(min_length=1, max_length=8192, repr=False)


def create_provider_settings_router(service: ProviderSettingsService) -> APIRouter:
    router = APIRouter(prefix="/account/provider", tags=["account"])

    @router.get("")
    def get_settings(
        owner: RequestOwner, response: Response
    ) -> RedactedProviderSettings | None:
        response.headers["Cache-Control"] = "no-store"
        return service.get_redacted(owner)

    @router.put("")
    async def save_settings(
        request: Request, owner: RequestOwner, response: Response
    ) -> RedactedProviderSettings:
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > 40 * 1024:
                raise HTTPException(
                    status_code=413, detail="Provider settings too large"
                )
            payload.extend(chunk)
        try:
            settings = ProviderSettingsInput.model_validate(loads(payload))
            result = await run_in_threadpool(
                service.save,
                owner,
                endpoint_origin=settings.endpoint_origin,
                model_id=settings.model_id,
                api_key=settings.api_key,
            )
        except (
            JSONDecodeError,
            UnicodeError,
            ValidationError,
            InvalidProviderSettings,
        ):
            raise HTTPException(
                status_code=422, detail="Invalid provider settings"
            ) from None
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.delete("", status_code=204)
    def delete_settings(owner: RequestOwner) -> Response:
        service.delete(owner)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    return router
