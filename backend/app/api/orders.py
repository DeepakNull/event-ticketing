import uuid

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit_user
from app.db.session import get_db
from app.models import User
from app.schemas.order import CheckoutOut, OrderOut, OrderSummary, VerifyPaymentIn
from app.services import orders as svc
from app.schemas.refund import RefundIn, RefundOut 
from app.services import refunds as refunds_svc

router = APIRouter(prefix="/api/v1", tags=["orders"])


@router.post(
    "/holds/{hold_id}/checkout",
    response_model=CheckoutOut,
    dependencies=[Depends(rate_limit_user("checkout", 10))],
)
async def checkout(
    hold_id: uuid.UUID,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 200 for both a new order and a replay of the same Idempotency-Key
    return await svc.create_checkout(db, user, hold_id, idempotency_key)


@router.post("/orders/{order_id}/verify-payment", response_model=OrderOut)
async def verify_payment(
    order_id: uuid.UUID,
    body: VerifyPaymentIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await svc.verify_payment(db, user, order_id, body)


@router.get("/orders/{order_id}", response_model=OrderOut)
async def get_order(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    order = await svc.get_owned_order(db, order_id, user)
    return await svc.build_order_view(db, order)


@router.get("/me/orders", response_model=list[OrderSummary])
async def my_orders(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await svc.list_my_orders(db, user)

@router.post(
    "/orders/{order_id}/refund",
    response_model=RefundOut,
    dependencies=[Depends(rate_limit_user("refund", 10))],
)
async def request_refund(
    order_id: uuid.UUID,
    body: RefundIn | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 200 for: refunded now, refund pending at the gateway, or "you already asked" (same refund each time)
    return await refunds_svc.request_refund(db, user, order_id, body.reason if body else None)