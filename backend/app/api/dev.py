import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.errors import AppError
from app.db.session import get_db
from app.models import User
from app.schemas.order import OrderOut
from app.services import orders as svc
from app.services.payment_gateway import FakeGateway, get_gateway

router = APIRouter(prefix="/api/v1/dev", tags=["dev: fake gateway only"])


@router.post("/fake-pay/{order_id}", response_model=OrderOut)
async def fake_pay(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pretend the customer paid at the bank, then fulfil the order. (Day 7 turns this into a signed fake webhook.)"""
    gateway = get_gateway()
    if not isinstance(gateway, FakeGateway):  # belt and braces: the router isn't even mounted otherwise
        raise AppError(404, "HTTP_404", "Not Found")
    order = await svc.get_owned_order(db, order_id, user)
    if order.gateway_order_id is None:
        raise AppError(400, "NO_PAYMENT_REQUIRED", "This order doesn't need a payment")
    payment = gateway.simulate_payment(order.gateway_order_id, order.amount_paise)
    order = await svc.fulfil_order(db, order.id, source="dev_fake_pay", payment=payment)
    return await svc.build_order_view(db, order)

