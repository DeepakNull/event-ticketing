import asyncio
import uuid
from collections import Counter

from sqlalchemy import select

from app.core import qr
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import Ticket
from tests.helpers import (
    EVENTS, ME_TICKETS, auth, buy_free_tickets, count, free_event, future, scan, set_ticket_status,
)


# ---------------------------------------------------------------- 1
async def test_forged_token_is_rejected(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    u, = await make_users(1)
    [ticket] = await buy_free_tickets(client, event, seats, u)
    org = auth(organizer_token)
    ticket_id, sig = ticket["qr_token"].split(".")

    flipped_sig = ("A" if sig[0] != "A" else "B") + sig[1:]                    # ONE character of the signature changed
    other_id = ("0" if ticket_id[0] != "0" else "1") + ticket_id[1:]           # ONE character of the id changed
    forged = [
        f"{ticket_id}.{flipped_sig}", f"{other_id}.{sig}", f"{ticket_id}.{'A' * len(sig)}",
        "nonsense", f"{ticket_id}.", f".{sig}", ticket_id,
    ]
    for token in forged:
        r = await scan(client, event["id"], org, token=token)
        body = r.json()
        assert r.status_code == 400 and body["result"] == "INVALID_TOKEN", token
        assert body["ticket"] is None and body["used_at"] is None

    assert (await scan(client, event["id"], org, token="x" * 500)).status_code == 422        # absurdly long
    assert (await scan(client, event["id"], org)).status_code == 422                          # neither field
    r = await scan(client, event["id"], org, token=ticket["qr_token"], ticket_code=ticket["code"])
    assert r.status_code == 422                                                               # both fields

    assert await count(Ticket, Ticket.status == "used") == 0   # none of that consumed the ticket
    r = await scan(client, event["id"], org, token=ticket["qr_token"])
    assert r.status_code == 200 and r.json()["result"] == "VALID"  # the genuine token still works


# ---------------------------------------------------------------- 2
async def test_token_from_event_a_at_event_b_returns_wrong_event(client, organizer_token, make_users):
    event_a, seats_a = await free_event(client, organizer_token, title="Event A")
    event_b, _ = await free_event(client, organizer_token, title="Event B")
    u, = await make_users(1)
    [ticket] = await buy_free_tickets(client, event_a, seats_a, u)
    org = auth(organizer_token)

    for body in ({"token": ticket["qr_token"]}, {"ticket_code": ticket["code"]}):
        r = await scan(client, event_b["id"], org, **body)
        assert r.status_code == 409
        assert r.json()["result"] == "WRONG_EVENT" and r.json()["ticket"] is None  # no details about someone else's event
    assert await count(Ticket, Ticket.status == "used") == 0

    r = await scan(client, event_a["id"], org, token=ticket["qr_token"])
    assert r.json()["result"] == "VALID"  # and at the right event it's fine


# ---------------------------------------------------------------- 3
async def test_only_the_events_own_organizer_may_check_in(
    client, organizer_token, other_organizer_token, attendee_token, make_users
):
    event, seats = await free_event(client, organizer_token)
    u, = await make_users(1)
    [ticket] = await buy_free_tickets(client, event, seats, u)
    body = {"token": ticket["qr_token"]}
    stats_url = f"{EVENTS}/{event['id']}/check-in/stats"

    assert (await scan(client, event["id"], auth(attendee_token), **body)).status_code == 403
    assert (await scan(client, event["id"], u["headers"], **body)).status_code == 403   # the holder can't scan their own
    assert (await scan(client, event["id"], auth(other_organizer_token), **body)).status_code == 403
    assert (await scan(client, event["id"], {}, **body)).status_code == 401
    assert (await scan(client, str(uuid.uuid4()), auth(organizer_token), **body)).status_code == 404
    for headers in (auth(attendee_token), auth(other_organizer_token)):
        assert (await client.get(stats_url, headers=headers)).status_code == 403
    assert (await client.get(stats_url)).status_code == 401
    assert await count(Ticket, Ticket.status == "used") == 0

    r = await scan(client, event["id"], auth(organizer_token), **body)
    assert r.status_code == 200 and r.json()["result"] == "VALID"


# ---------------------------------------------------------------- 4
async def test_first_scan_is_valid_and_the_second_is_already_used(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    a, b = await make_users(2)
    [t1] = await buy_free_tickets(client, event, seats, a, start=0)
    [t2] = await buy_free_tickets(client, event, seats, b, start=1)
    org = auth(organizer_token)
    me = (await client.get("/api/v1/me", headers=org)).json()

    first = await scan(client, event["id"], org, token=t1["qr_token"])
    body = first.json()
    assert first.status_code == 200 and body["result"] == "VALID" and body["used_at"]
    assert body["ticket"]["seat_label"] == "A1" and body["ticket"]["attendee_name"] == "User 0"
    assert body["ticket"]["code"] == t1["code"]

    second = await scan(client, event["id"], org, token=t1["qr_token"])
    assert second.status_code == 409 and second.json()["result"] == "ALREADY_USED"
    assert second.json()["used_at"] == body["used_at"]  # the original scan time, not "now"
    assert second.json()["ticket"]["seat_label"] == "A1"

    mine = (await client.get(f"/api/v1/tickets/{t1['id']}", headers=a["headers"])).json()
    assert mine["status"] == "used" and mine["used_at"] == body["used_at"]
    async with SessionLocal() as s:
        row = await s.get(Ticket, uuid.UUID(t1["id"]))
    assert str(row.checked_in_by) == me["id"]
    assert await count(Ticket, Ticket.status == "used") == 1

    # the manual fallback: staff typing the code sloppily (lowercase, no dashes, trailing spaces)
    typed = t2["code"].replace("-", "").lower() + "  "
    r = await scan(client, event["id"], org, ticket_code=typed)
    assert r.status_code == 200 and r.json()["result"] == "VALID" and r.json()["ticket"]["seat_label"] == "A2"
    r = await scan(client, event["id"], org, ticket_code=t2["code"])
    assert r.status_code == 409 and r.json()["result"] == "ALREADY_USED"
    assert await count(Ticket, Ticket.status == "used") == 2


# ---------------------------------------------------------------- 5
async def test_20_concurrent_scans_produce_exactly_one_valid(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    u, = await make_users(1)
    [ticket] = await buy_free_tickets(client, event, seats, u)
    org = auth(organizer_token)

    results = await asyncio.gather(
        *[scan(client, event["id"], org, token=ticket["qr_token"]) for _ in range(20)]
    )

    outcomes = Counter((r.status_code, r.json()["result"]) for r in results)
    assert outcomes == {(200, "VALID"): 1, (409, "ALREADY_USED"): 19}, outcomes
    assert len({r.json()["used_at"] for r in results}) == 1  # all 20 agree on the winner's timestamp
    async with SessionLocal() as s:
        row = await s.get(Ticket, uuid.UUID(ticket["id"]))
    assert row.status == "used" and row.used_at is not None and row.checked_in_by is not None
    assert await count(Ticket, Ticket.status == "used") == 1


# ---------------------------------------------------------------- 6
async def test_refunded_ticket_is_rejected(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    u, = await make_users(1)
    [ticket] = await buy_free_tickets(client, event, seats, u)
    await set_ticket_status(ticket["id"], "refunded")
    org = auth(organizer_token)

    for body in ({"token": ticket["qr_token"]}, {"ticket_code": ticket["code"]}):
        r = await scan(client, event["id"], org, **body)
        assert r.status_code == 409 and r.json()["result"] == "REFUNDED"
        assert r.json()["ticket"]["seat_label"] == "A1" and r.json()["used_at"] is None
    assert await count(Ticket, Ticket.status == "used") == 0
    assert await count(Ticket, Ticket.status == "refunded") == 1  # scanning didn't change it


# ---------------------------------------------------------------- 7
async def test_unknown_ids_and_codes_are_handled(client, organizer_token, make_users):
    event, _ = await free_event(client, organizer_token)
    org = auth(organizer_token)

    # perfectly formed and correctly signed, but the ticket doesn't exist
    ghost = qr.make_qr_token(uuid.uuid4(), uuid.UUID(event["id"]))
    for body in (
        {"token": ghost},
        {"ticket_code": "ABCD-EFGH-JKMN"},   # well-formed code, unknown ticket
        {"ticket_code": "123"},              # not even the right shape
        {"ticket_code": "!!!! ???? ####"},
    ):
        r = await scan(client, event["id"], org, **body)
        assert r.status_code == 400 and r.json()["result"] == "INVALID_TOKEN", body
        assert r.json()["ticket"] is None

    u, = await make_users(1)
    assert (await client.get(f"/api/v1/tickets/{uuid.uuid4()}", headers=u["headers"])).status_code == 404


# ---------------------------------------------------------------- 8
async def test_stats_are_correct(client, organizer_token, make_users):
    event, seats = await free_event(client, organizer_token)
    users = await make_users(5)
    tickets = []
    for i, u in enumerate(users):
        tickets += await buy_free_tickets(client, event, seats, u, start=i)
    org = auth(organizer_token)
    url = f"{EVENTS}/{event['id']}/check-in/stats"

    zero = {"event_id": event["id"], "sold": 5, "checked_in": 0, "remaining": 5, "refunded": 0}
    assert (await client.get(url, headers=org)).json() == zero

    for t in tickets[:2]:
        assert (await scan(client, event["id"], org, token=t["qr_token"])).json()["result"] == "VALID"
    assert (await scan(client, event["id"], org, token=tickets[0]["qr_token"])).json()["result"] == "ALREADY_USED"
    await set_ticket_status(tickets[4]["id"], "refunded")

    final = (await client.get(url, headers=org)).json()
    assert final == {"event_id": event["id"], "sold": 4, "checked_in": 2, "remaining": 2, "refunded": 1}


# ---------------------------------------------------------------- 9
async def test_my_tickets_shows_only_your_own_grouped_by_event(client, organizer_token, make_users):
    e1, s1 = await free_event(client, organizer_token, title="Later Event", starts_at=future(days=20))
    e2, s2 = await free_event(client, organizer_token, title="Sooner Event", starts_at=future(days=5))
    a, b = await make_users(2)
    a1 = await buy_free_tickets(client, e1, s1, a, n=2, start=0)
    a2 = await buy_free_tickets(client, e2, s2, a, n=1, start=0)
    b1 = await buy_free_tickets(client, e1, s1, b, n=1, start=5)

    mine = (await client.get(ME_TICKETS, headers=a["headers"])).json()
    assert [g["event"]["title"] for g in mine] == ["Sooner Event", "Later Event"]  # next event first
    by_title = {g["event"]["title"]: g["tickets"] for g in mine}
    assert {t["id"] for t in by_title["Later Event"]} == {t["id"] for t in a1}
    assert {t["id"] for t in by_title["Sooner Event"]} == {t["id"] for t in a2}
    assert b1[0]["id"] not in {t["id"] for g in mine for t in g["tickets"]}

    first = by_title["Later Event"][0]
    assert first["seat_label"] == "A1" and first["status"] == "valid" and first["category_name"] == "Open"
    token_ticket_id, sig = qr.split_qr_token(first["qr_token"])
    assert str(token_ticket_id) == first["id"]
    assert qr.signature_matches(token_ticket_id, uuid.UUID(e1["id"]), sig)

    theirs = (await client.get(ME_TICKETS, headers=b["headers"])).json()
    assert len(theirs) == 1 and [t["id"] for t in theirs[0]["tickets"]] == [b1[0]["id"]]
    assert (await client.get(ME_TICKETS)).status_code == 401

    url = f"/api/v1/tickets/{a1[0]['id']}"  # the single-ticket endpoint is owner-only too
    ok = await client.get(url, headers=a["headers"])
    assert ok.status_code == 200 and ok.json()["event"]["title"] == "Later Event" and ok.json()["qr_token"]
    assert (await client.get(url, headers=b["headers"])).status_code == 403
    assert (await client.get(url)).status_code == 401


# ---------------------------------------------------------------- 10
async def test_check_in_is_rate_limited_per_organizer(client, organizer_token, monkeypatch):
    event, _ = await free_event(client, organizer_token)
    org = auth(organizer_token)
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)  # conftest turns it off for every other test

    codes = [(await scan(client, event["id"], org, token="nonsense")).status_code for _ in range(60)]
    assert set(codes) == {400}  # 60 scans a minute are fine (all INVALID_TOKEN here)

    r = await scan(client, event["id"], org, token="nonsense")
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"