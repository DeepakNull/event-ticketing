from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.services import webhooks as svc

router = APIRouter(prefix="/api/v1", tags=["webhooks"])


@router.post("/webhooks/razorpay")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None),
    x_razorpay_event_id: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    # Raw bytes, NOT a Pydantic model: the signature is computed over the exact bytes Razorpay sent.
    # Parsing and re-serializing JSON would change whitespace and break the HMAC.
    raw = await request.body()
    return await svc.process_incoming(db, raw, x_razorpay_signature, x_razorpay_event_id)