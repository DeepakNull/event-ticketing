import abc
import asyncio
import hashlib
import hmac
import logging
import uuid
import time 
import json 
from dataclasses import dataclass, field
from functools import lru_cache

from app.core.config import get_settings

log = logging.getLogger("app.gateway")

GATEWAY_TIMEOUT_SECONDS = 15


class GatewayError(Exception):
    """Anything that goes wrong talking to the payment provider (network, 4xx/5xx, timeout)."""


@dataclass
class GatewayOrder:
    id: str
    amount_paise: int
    currency: str = "INR"
    receipt: str = ""


@dataclass
class GatewayPayment:
    id: str
    order_id: str          # the gateway's order id
    status: str            # created | authorized | captured | failed | refunded
    amount_paise: int
    method: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class GatewayRefund:
    id: str
    payment_id: str
    amount_paise: int
    status: str            # pending | processed | failed


# ---- signatures (shared by the real and the fake gateway) ----
def checkout_signature(secret: str, gateway_order_id: str, payment_id: str) -> str:
    """What Razorpay's checkout returns to the browser: HMAC-SHA256 of 'order_id|payment_id'."""
    return hmac.new(secret.encode(), f"{gateway_order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def webhook_signature(secret: str, raw_body: bytes) -> str:
    """What Razorpay puts in X-Razorpay-Signature: HMAC-SHA256 of the raw request body."""
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())  # constant time: no timing side channel


# Which payment status each webhook event type means
EVENT_PAYMENT_STATUS = {
    "payment.authorized": "authorized",
    "payment.captured": "captured",
    "payment.failed": "failed",
    "order.paid": "captured",
}


def build_razorpay_event(
    event_type: str, gateway_order_id: str, payment_id: str, amount_paise: int, method: str = "upi"
) -> bytes:
    """A webhook body in Razorpay's shape (fake gateway, tests and the replay script all use this)."""
    payment = {
        "id": payment_id, "entity": "payment", "amount": amount_paise, "currency": "INR",
        "status": EVENT_PAYMENT_STATUS[event_type], "order_id": gateway_order_id, "method": method,
    }
    payload: dict = {"payment": {"entity": payment}}
    contains = ["payment"]
    if event_type == "order.paid":  # this event also carries the order
        payload["order"] = {"entity": {
            "id": gateway_order_id, "entity": "order", "amount": amount_paise,
            "amount_paid": amount_paise, "currency": "INR", "status": "paid",
        }}
        contains.append("order")
    body = {
        "entity": "event", "account_id": "acc_fake", "event": event_type,
        "contains": contains, "payload": payload, "created_at": int(time.time()),
    }
    return json.dumps(body, separators=(",", ":")).encode()


# ---- the interface ----
class PaymentGateway(abc.ABC):
    name: str
    key_id: str  # the public key the browser needs to open the checkout modal

    @abc.abstractmethod
    async def create_order(self, amount_paise: int, receipt: str, notes: dict | None = None) -> GatewayOrder: ...

    @abc.abstractmethod
    async def fetch_order_payments(self, gateway_order_id: str) -> list[GatewayPayment]: ...

    @abc.abstractmethod
    async def refund(self, payment_id: str, amount_paise: int, notes: dict | None = None) -> GatewayRefund: ...

    @abc.abstractmethod
    def verify_webhook_signature(self, raw_body: bytes, signature: str) -> bool: ...

    @abc.abstractmethod
    def verify_checkout_signature(self, gateway_order_id: str, payment_id: str, signature: str) -> bool: ...


# ---- real Razorpay ----
class RazorpayGateway(PaymentGateway):
    name = "razorpay"

    def __init__(self, key_id: str, key_secret: str, webhook_secret: str):
        import razorpay  # imported here so the fake gateway works even without the SDK installed

        self.key_id = key_id
        self._key_secret = key_secret
        self._webhook_secret = webhook_secret
        self._client = razorpay.Client(auth=(key_id, key_secret))

    async def _call(self, fn, *args):
        """Run a blocking SDK call in a thread, bounded by a timeout. Every failure becomes GatewayError."""
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn, *args), timeout=GATEWAY_TIMEOUT_SECONDS)
        except Exception as exc:
            log.error("razorpay call failed: %s", exc)  # message only, never the keys
            raise GatewayError(str(exc) or exc.__class__.__name__) from exc

    async def create_order(self, amount_paise, receipt, notes=None):
        data = await self._call(
            self._client.order.create,
            # if Razorpay ever rejects payment_capture, delete it and enable automatic capture in the dashboard
            {"amount": amount_paise, "currency": "INR", "receipt": receipt, "payment_capture": 1, "notes": notes or {}},
        )
        return GatewayOrder(id=data["id"], amount_paise=data["amount"], currency=data["currency"], receipt=receipt)

    async def fetch_order_payments(self, gateway_order_id):
        data = await self._call(self._client.order.payments, gateway_order_id)
        return [
            GatewayPayment(
                id=p["id"], order_id=gateway_order_id, status=p["status"],
                amount_paise=p["amount"], method=p.get("method"), raw=p,
            )
            for p in data.get("items", [])
        ]

    async def refund(self, payment_id, amount_paise, notes=None):  # used from Day 7/9
        data = await self._call(self._client.payment.refund, payment_id, amount_paise, {"notes": notes or {}})
        return GatewayRefund(
            id=data["id"], payment_id=payment_id, amount_paise=data["amount"], status=data.get("status", "pending")
        )

    def verify_webhook_signature(self, raw_body, signature):
        if not self._webhook_secret:
            return False  # never "verify" with an empty key
        return _same(webhook_signature(self._webhook_secret, raw_body), signature)

    def verify_checkout_signature(self, gateway_order_id, payment_id, signature):
        return _same(checkout_signature(self._key_secret, gateway_order_id, payment_id), signature)


# ---- fake (tests, local dev, the Day 10 load test) ----
FAKE_SECRET = "fake_gateway_secret_for_tests_only"


class FakeGateway(PaymentGateway):
    name = "fake"
    key_id = "fake_key_id"

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.orders: dict[str, GatewayOrder] = {}
        self.payments: dict[str, list[GatewayPayment]] = {}  # keyed by gateway order id
        self.refunds: list[GatewayRefund] = []

    async def create_order(self, amount_paise, receipt, notes=None):
        order = GatewayOrder(
            id=f"order_fake_{uuid.uuid4().hex[:14]}", amount_paise=amount_paise, currency="INR", receipt=receipt
        )
        self.orders[order.id] = order
        return order

    def simulate_payment(self, gateway_order_id: str, amount_paise: int, status: str = "captured") -> GatewayPayment:
        """Pretend the customer paid at the bank. Needs only the amount, so it also works when the
        order was created by a different server process (multi-worker load test)."""
        payment = GatewayPayment(
            id=f"pay_fake_{uuid.uuid4().hex[:14]}", order_id=gateway_order_id,
            status=status, amount_paise=amount_paise, method="fake",
        )
        self.payments.setdefault(gateway_order_id, []).append(payment)
        return payment

    async def fetch_order_payments(self, gateway_order_id):
        return list(self.payments.get(gateway_order_id, []))

    async def refund(self, payment_id, amount_paise, notes=None):
        refund = GatewayRefund(
            id=f"rfnd_fake_{uuid.uuid4().hex[:14]}", payment_id=payment_id,
            amount_paise=amount_paise, status="processed",
        )
        self.refunds.append(refund)
        return refund

    def verify_webhook_signature(self, raw_body, signature):
        return _same(webhook_signature(FAKE_SECRET, raw_body), signature)

    def verify_checkout_signature(self, gateway_order_id, payment_id, signature):
        return _same(checkout_signature(FAKE_SECRET, gateway_order_id, payment_id), signature)

    # helpers for tests (the real gateway signs on Razorpay's side)
    def sign_checkout(self, gateway_order_id: str, payment_id: str) -> str:
        return checkout_signature(FAKE_SECRET, gateway_order_id, payment_id)

    def sign_webhook(self, raw_body: bytes) -> str:
        return webhook_signature(FAKE_SECRET, raw_body)


@lru_cache
def get_gateway() -> PaymentGateway:
    s = get_settings()
    if s.payment_gateway == "razorpay":
        if not (s.razorpay_key_id and s.razorpay_key_secret):
            raise RuntimeError("PAYMENT_GATEWAY=razorpay needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET")
        return RazorpayGateway(s.razorpay_key_id, s.razorpay_key_secret, s.razorpay_webhook_secret)
    return FakeGateway()

def build_razorpay_refund_event(event_type: str, refund_id: str, payment_id: str, amount_paise: int) -> bytes:
    """A refund.processed / refund.failed webhook body in Razorpay's shape."""
    status = "processed" if event_type == "refund.processed" else "failed"
    body = {
        "entity": "event", "account_id": "acc_fake", "event": event_type, "contains": ["refund", "payment"],
        "payload": {"refund": {"entity": {
            "id": refund_id, "entity": "refund", "amount": amount_paise, "currency": "INR",
            "payment_id": payment_id, "status": status,
        }}},
        "created_at": int(time.time()),
    }
    return json.dumps(body, separators=(",", ":")).encode()