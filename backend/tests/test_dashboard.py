import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.db.session import SessionLocal
from app.models import Hold, Order, OrderItem, Payment, Refund, Seat, Ticket, User
from app.services.orders import new_ticket_code
from tests.helpers import auth, buy_free_tickets, free_event, published_event, scan

UTC = timezone.utc
BASE = "/api/v1/organizer/events"
CATEGORIES = [
    {"name": "VIP", "price_paise": 100000, "rows": 1, "seats_per_row": 5},       # 5 seats
    {"name": "General", "price_paise": 50000, "rows": 2, "seats_per_row": 5},    # 10 seats
]


async def seed_paid_order(event_id, user_id, seats_with_price, paid_at, *, refunded=False, used_first=False):
    """Insert a finished order straight into the database at a FIXED time, so the dashboard has known numbers."""
    order_id, hold_id = uuid.uuid4(), uuid.uuid4()
    amount = sum(price for _, price in seats_with_price)
    async with SessionLocal() as s:
        s.add(Hold(id=hold_id, event_id=event_id, user_id=user_id, status="converted",
                   expires_at=paid_at, created_at=paid_at - timedelta(minutes=6)))
        await s.flush()
        s.add(Order(id=order_id, user_id=user_id, event_id=event_id, hold_id=hold_id,
                    status="refunded" if refunded else "paid", amount_paise=amount, currency="INR",
                    idempotency_key=f"fx-{order_id}", gateway_order_id=f"order_fx_{order_id.hex[:12]}",
                    paid_at=paid_at, created_at=paid_at - timedelta(minutes=5)))
        await s.flush()
        payment = Payment(id=uuid.uuid4(), order_id=order_id, gateway_payment_id=f"pay_fx_{order_id.hex[:12]}",
                          status="refunded" if refunded else "captured", amount_paise=amount, method="upi", raw={})
        s.add(payment)
        for i, (seat_id, price) in enumerate(seats_with_price):
            used = used_first and i == 0
            s.add(OrderItem(order_id=order_id, seat_id=seat_id, price_paise=price))
            s.add(Ticket(order_id=order_id, event_id=event_id, seat_id=seat_id, user_id=user_id,
                         code=new_ticket_code(), created_at=paid_at,
                         status="refunded" if refunded else ("used" if used else "valid"),
                         used_at=paid_at + timedelta(hours=1) if used else None))
        await s.flush()
        if refunded:
            s.add(Refund(order_id=order_id, payment_id=payment.id, amount_paise=amount, status="processed",
                         reason="fixture", processed_at=paid_at + timedelta(minutes=30)))
        await s.execute(update(Seat).where(Seat.id.in_([sid for sid, _ in seats_with_price]))
                        .values(status="available" if refunded else "sold"))
        await s.commit()


async def seed_unpaid(event_id, user_id):
    """One abandoned hold, and one hold whose order was never paid."""
    at = datetime(2027, 1, 10, 13, 0, tzinfo=UTC)
    async with SessionLocal() as s:
        abandoned = Hold(id=uuid.uuid4(), event_id=event_id, user_id=user_id, status="expired",
                         expires_at=at, created_at=at - timedelta(minutes=10))
        stuck = Hold(id=uuid.uuid4(), event_id=event_id, user_id=user_id, status="expired",
                     expires_at=at, created_at=at - timedelta(minutes=20))
        s.add_all([abandoned, stuck])
        await s.flush()
        s.add(Order(id=uuid.uuid4(), user_id=user_id, event_id=event_id, hold_id=stuck.id, status="expired",
                    amount_paise=50000, currency="INR", idempotency_key="fx-unpaid", paid_at=None,
                    created_at=at - timedelta(minutes=19)))
        await s.commit()


# ---------------------------------------------------------------- 5
async def test_dashboard_numbers_match_hand_computed_values(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token, categories=CATEGORIES)
    vip_id = (await client.get(f"/api/v1/events/{event['id']}")).json()["categories"][0]["id"]
    vip = [uuid.UUID(s["id"]) for s in seats if s["category_id"] == vip_id]
    general = [uuid.UUID(s["id"]) for s in seats if s["category_id"] != vip_id]
    u1, u2, u3, u4, u5 = await make_users(5)
    eid, day = uuid.UUID(event["id"]), datetime(2027, 1, 10, tzinfo=UTC)

    await seed_paid_order(eid, u1["id"], [(vip[0], 100000), (vip[1], 100000)], day.replace(hour=9, minute=10), used_first=True)
    await seed_paid_order(eid, u2["id"], [(general[0], 50000)], day.replace(hour=9, minute=40))
    await seed_paid_order(eid, u3["id"], [(g, 50000) for g in general[1:5]], day.replace(hour=11, minute=5))
    await seed_paid_order(eid, u4["id"], [(vip[2], 100000)], day.replace(hour=12, minute=30), refunded=True)
    await seed_unpaid(eid, u5["id"])
    base, org = f"{BASE}/{event['id']}", auth(organizer_token)

    s = (await client.get(f"{base}/stats/summary", headers=org)).json()
    assert (s["capacity"], s["tickets_sold"], s["checked_in"], s["tickets_refunded"]) == (15, 7, 1, 1)
    assert s["sold_pct"] == 46.7
    assert (s["gross_revenue_paise"], s["refunds_paise"], s["refunds_pending_paise"], s["net_revenue_paise"]) == (550000, 100000, 0, 450000)
    assert s["funnel"] == {"holds_created": 6, "orders_created": 5, "orders_paid": 4,
                           "hold_to_order_pct": 83.3, "order_to_paid_pct": 80.0}

    h = (await client.get(f"{base}/stats/sales-by-hour", params={"tz": "UTC"}, headers=org)).json()
    rows = h["hours"]
    assert [datetime.fromisoformat(r["hour"]) for r in rows] == [day.replace(hour=x) for x in (9, 10, 11, 12)]  # 10:00 had no sales but is present
    assert [r["orders"] for r in rows] == [2, 0, 1, 1]
    assert [r["tickets"] for r in rows] == [3, 0, 4, 1]
    assert [r["revenue_paise"] for r in rows] == [250000, 0, 200000, 100000]
    assert [r["cumulative_revenue_paise"] for r in rows] == [250000, 250000, 450000, 550000]
    assert [r["cumulative_tickets"] for r in rows] == [3, 3, 7, 8]
    assert [r["revenue_change_paise"] for r in rows] == [None, -250000, 200000, -100000]  # LAG is null for the first hour
    assert [r["revenue_rank"] for r in rows] == [1, 4, 2, 3]

    c = (await client.get(f"{base}/stats/revenue-by-category", headers=org)).json()
    assert c["total_revenue_paise"] == 450000  # equals net revenue above
    vip_row, gen_row = c["categories"]
    assert (vip_row["name"], vip_row["capacity"], vip_row["tickets_sold"], vip_row["revenue_paise"]) == ("VIP", 5, 2, 200000)
    assert (gen_row["name"], gen_row["capacity"], gen_row["tickets_sold"], gen_row["revenue_paise"]) == ("General", 10, 5, 250000)
    assert (vip_row["sell_through_pct"], gen_row["sell_through_pct"]) == (40.0, 50.0)
    assert (vip_row["revenue_share_pct"], gen_row["revenue_share_pct"]) == (44.4, 55.6)
    assert (vip_row["revenue_rank"], gen_row["revenue_rank"]) == (2, 1)

    ist = (await client.get(f"{base}/stats/sales-by-hour", headers=org)).json()  # the default timezone is IST
    assert ist["tz"] == "Asia/Kolkata"
    assert datetime.fromisoformat(ist["hours"][0]["hour"]) == datetime(2027, 1, 10, 8, 30, tzinfo=UTC)  # 14:00 IST
    assert (await client.get(f"{base}/stats/sales-by-hour", params={"tz": "Mars/Olympus"}, headers=org)).status_code == 422

    empty, _ = await published_event(client, organizer_token, title="Nothing sold")  # an event with no sales at all
    e_base = f"{BASE}/{empty['id']}"
    assert (await client.get(f"{e_base}/stats/sales-by-hour", headers=org)).json()["hours"] == []
    e = (await client.get(f"{e_base}/stats/summary", headers=org)).json()
    assert (e["tickets_sold"], e["sold_pct"], e["net_revenue_paise"], e["funnel"]["order_to_paid_pct"]) == (0, 0.0, 0, 0.0)


# ---------------------------------------------------------------- 6
async def test_another_organizer_gets_403(client, organizer_token, other_organizer_token, attendee_token):
    event, _ = await published_event(client, organizer_token)
    base = f"{BASE}/{event['id']}"
    urls = [f"{base}/stats/summary", f"{base}/stats/sales-by-hour", f"{base}/stats/revenue-by-category",
            f"{base}/attendees", f"{base}/attendees.csv"]
    for url in urls:
        assert (await client.get(url, headers=auth(organizer_token))).status_code == 200, url
        assert (await client.get(url, headers=auth(other_organizer_token))).status_code == 403, url
        assert (await client.get(url, headers=auth(attendee_token))).status_code == 403, url
        assert (await client.get(url)).status_code == 401, url
    assert (await client.get(f"{BASE}/{uuid.uuid4()}/stats/summary", headers=auth(organizer_token))).status_code == 404


# ---------------------------------------------------------------- 7
async def test_csv_rows_are_correct(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    users = await make_users(4)
    names = ['Asha "Ace" Verma', "Ravi, Jr.", "=1+1", "Zoë Müller"]  # a quote, a comma, a formula and non-ASCII
    async with SessionLocal() as s:
        for u, name in zip(users, names):
            await s.execute(update(User).where(User.id == u["id"]).values(name=name))
        await s.commit()
    tickets = []
    for i, u in enumerate(users):
        tickets += await buy_free_tickets(client, event, seats, u, start=i)
    org = auth(organizer_token)
    assert (await scan(client, event["id"], org, token=tickets[0]["qr_token"])).json()["result"] == "VALID"

    url = f"{BASE}/{event['id']}/attendees.csv"

    def parse(response):
        return list(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))

    r = await client.get(url, headers=org)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="attendees-' in r.headers["content-disposition"]
    rows = parse(r)
    assert rows[0] == ["ticket_code", "status", "attendee_name", "attendee_email", "category", "seat",
                       "purchased_at", "checked_in_at", "order_id"]
    assert len(rows) == 5
    by_name = {row[2]: row for row in rows[1:]}
    shown = ['Asha "Ace" Verma', "Ravi, Jr.", "'=1+1", "Zoë Müller"]  # the formula is neutralised with a leading quote
    assert set(by_name) == set(shown)
    for i, (name, ticket) in enumerate(zip(shown, tickets)):
        row = by_name[name]
        assert row[0] == ticket["code"] and row[4] == "Open" and row[5] == f"A{i + 1}" and row[8] == ticket["order_id"]
        assert row[1] == ("used" if i == 0 else "valid") and "@example.com" in row[3] and row[6]
        assert bool(row[7]) == (i == 0)  # only the scanned ticket has a check-in time

    assert [r_[2] for r_ in parse(await client.get(url, params={"q": "ravi"}, headers=org))[1:]] == ["Ravi, Jr."]
    assert len(parse(await client.get(url, params={"q": tickets[2]["code"].lower()}, headers=org))) == 2  # by ticket code
    assert len(parse(await client.get(url, params={"q": "%"}, headers=org))) == 1  # '%' is not a wildcard: header only

    page = (await client.get(f"{BASE}/{event['id']}/attendees", params={"page": 2, "page_size": 3}, headers=org)).json()
    assert page["total"] == 4 and page["page"] == 2 and len(page["items"]) == 1
    found = (await client.get(f"{BASE}/{event['id']}/attendees", params={"q": "zo"}, headers=org)).json()
    assert [i["attendee_name"] for i in found["items"]] == ["Zoë Müller"] and found["items"][0]["seat_label"] == "A4"
    assert (await client.get(f"{BASE}/{event['id']}/attendees", params={"page_size": 0}, headers=org)).status_code == 422