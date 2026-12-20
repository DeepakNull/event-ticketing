import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.errors import AppError
from app.db.session import get_db
from app.models import User
from app.schemas.order import OrderOut
from app.services import orders as svc
from app.services import webhooks
from app.services.payment_gateway import FakeGateway, build_razorpay_event, get_gateway

router = APIRouter(prefix="/api/v1/dev", tags=["dev: fake gateway only"])


@router.post("/fake-pay/{order_id}", response_model=OrderOut)
async def fake_pay(
    order_id: uuid.UUID,
    full: bool = Query(False, description="send the realistic trio: authorized, captured, order.paid"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pretend the customer paid, then deliver SIGNED webhooks through the real handler (same code path as Razorpay)."""
    gateway = get_gateway()
    if not isinstance(gateway, FakeGateway):
        raise AppError(404, "HTTP_404", "Not Found")
    order = await svc.get_owned_order(db, order_id, user)
    if order.gateway_order_id is None:
        raise AppError(400, "NO_PAYMENT_REQUIRED", "This order doesn't need a payment")
    gorder_id, amount = order.gateway_order_id, order.amount_paise  # plain values: the session commits below

    payment = gateway.simulate_payment(gorder_id, amount)
    events = ["payment.authorized", "payment.captured", "order.paid"] if full else ["payment.captured"]
    for event_type in events:
        raw = build_razorpay_event(event_type, gorder_id, payment.id, amount)
        await webhooks.process_incoming(db, raw, gateway.sign_webhook(raw), f"evt_fake_{uuid.uuid4().hex}")

    order = await svc.get_owned_order(db, order_id, user)
    return await svc.build_order_view(db, order)