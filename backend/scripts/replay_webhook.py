"""Fabricate and replay signed Razorpay-style webhooks. Run from backend/.

1) make payload files for an existing pending order (use --out: PowerShell's '>' writes UTF-16, which breaks JSON):
   python -m scripts.replay_webhook make --event payment.captured --order-id order_XXX --payment-id pay_XXX --amount 99800 --out captured.json
   python -m scripts.replay_webhook make --event order.paid       --order-id order_XXX --payment-id pay_XXX --amount 99800 --out paid.json

2) send them:
   python -m scripts.replay_webhook send captured.json --fake --times 3                  # duplicates: one fulfilment
   python -m scripts.replay_webhook send paid.json captured.json --fake --delay 1        # order.paid first, then captured
   python -m scripts.replay_webhook send captured.json --fake --concurrent --times 5     # a retry storm
   python -m scripts.replay_webhook send captured.json --url https://localhost:8000/api/v1/webhooks/razorpay --secret YOUR_WEBHOOK_SECRET
"""
import argparse
import asyncio
import hashlib
import sys
import uuid
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.services.payment_gateway import EVENT_PAYMENT_STATUS, FAKE_SECRET, build_razorpay_event, webhook_signature

DEFAULT_URL = "http://localhost:8000/api/v1/webhooks/razorpay"


def cmd_make(args) -> None:
    raw = build_razorpay_event(args.event, args.order_id, args.payment_id, args.amount)
    Path(args.out).write_bytes(raw)
    print(f"wrote {args.out} ({len(raw)} bytes)")


async def cmd_send(args) -> None:
    secret = FAKE_SECRET if args.fake else (args.secret or get_settings().razorpay_webhook_secret)
    if not secret:
        sys.exit("No webhook secret: pass --secret, or --fake, or set RAZORPAY_WEBHOOK_SECRET")
    if args.event_id and len(args.files) > 1:
        sys.exit("--event-id only makes sense with a single file")

    jobs = []
    for _ in range(args.times):
        for path in args.files:
            raw = Path(path).read_bytes()  # the exact bytes get signed AND sent
            if args.event_id:
                event_id = args.event_id
            elif args.unique:
                event_id = f"evt_replay_{uuid.uuid4().hex[:12]}"  # a new id every time
            else:
                event_id = "evt_replay_" + hashlib.sha256(raw).hexdigest()[:16]  # same file = same id = duplicate
            jobs.append((path, raw, event_id))

    async with httpx.AsyncClient(timeout=30) as client:
        async def one(path: str, raw: bytes, event_id: str) -> None:
            r = await client.post(
                args.url, content=raw,
                headers={"X-Razorpay-Signature": webhook_signature(secret, raw),
                         "X-Razorpay-Event-Id": event_id, "Content-Type": "application/json"},
            )
            print(f"{path:18} {event_id:28} -> {r.status_code} {r.text[:100]}")

        if args.concurrent:
            await asyncio.gather(*[one(*j) for j in jobs])
        else:
            for i, job in enumerate(jobs):
                if i and args.delay:
                    await asyncio.sleep(args.delay)
                await one(*job)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    mk = sub.add_parser("make", help="write a webhook payload file")
    mk.add_argument("--event", required=True, choices=sorted(EVENT_PAYMENT_STATUS))
    mk.add_argument("--order-id", required=True, help="the GATEWAY order id (order_...)")
    mk.add_argument("--payment-id", required=True)
    mk.add_argument("--amount", type=int, required=True, help="in paise")
    mk.add_argument("--out", required=True)

    sd = sub.add_parser("send", help="sign and send payload files")
    sd.add_argument("files", nargs="+")
    sd.add_argument("--url", default=DEFAULT_URL)
    sd.add_argument("--secret", help="webhook secret (default: RAZORPAY_WEBHOOK_SECRET from .env)")
    sd.add_argument("--fake", action="store_true", help="sign with the fake gateway's secret")
    sd.add_argument("--times", type=int, default=1, help="repeat the whole list N times")
    sd.add_argument("--delay", type=float, default=0, help="seconds between sends")
    sd.add_argument("--concurrent", action="store_true", help="send everything at once")
    sd.add_argument("--event-id", help="force one event id (single file only)")
    sd.add_argument("--unique", action="store_true", help="new event id for every send (not duplicates)")

    args = parser.parse_args()
    if args.cmd == "make":
        cmd_make(args)
    else:
        asyncio.run(cmd_send(args))


if __name__ == "__main__":
    main()