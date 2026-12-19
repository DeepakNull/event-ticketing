"""Checks that your Razorpay TEST keys work. Run from backend/:  python -m scripts.razorpay_smoke"""
import asyncio
import sys

from app.core.config import get_settings
from app.services.payment_gateway import GatewayError, get_gateway


async def main() -> None:
    s = get_settings()
    if s.payment_gateway != "razorpay":
        sys.exit("Set PAYMENT_GATEWAY=razorpay in .env first")
    if not s.razorpay_key_id.startswith("rzp_test_"):
        sys.exit("Refusing to run: RAZORPAY_KEY_ID is not a TEST key")

    gateway = get_gateway()
    try:
        order = await gateway.create_order(10000, receipt="smoke-test-1")  # 10000 paise = Rs 100
    except GatewayError as exc:
        sys.exit(f"FAILED: {exc}")
    print(f"created order {order.id}  amount={order.amount_paise} {order.currency}")

    payments = await gateway.fetch_order_payments(order.id)
    print(f"payments on this order so far: {len(payments)} (expected 0)")


asyncio.run(main())