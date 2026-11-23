"""Provider-neutral HTTP edge for verified billing events."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from billing.service import BillingService, EventOutcome, InvalidBillingEvent

MAX_EVENT_BYTES = 256 * 1024


def create_billing_router(
    service: BillingService, *, signature_header: str
) -> APIRouter:
    router = APIRouter(prefix="/billing", tags=["billing"])

    @router.post("/webhook")
    async def webhook(request: Request) -> dict[str, EventOutcome]:
        signature = request.headers.get(signature_header)
        if not signature or len(signature) > 8192:
            raise HTTPException(status_code=400, detail="Invalid billing event")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_EVENT_BYTES:
                raise HTTPException(status_code=413, detail="Billing event too large")
            payload.extend(chunk)
        try:
            outcome = await run_in_threadpool(
                service.process, bytes(payload), signature
            )
        except InvalidBillingEvent:
            raise HTTPException(
                status_code=400, detail="Invalid billing event"
            ) from None
        return {"outcome": outcome}

    return router
