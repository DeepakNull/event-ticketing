import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.db.session import SessionLocal
from app.models import Event, Seat
from app.services.events import row_label

EVENTS = "/api/v1/events"
MY_EVENTS = "/api/v1/me/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def future(days: int = 30) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def payload(**overrides) -> dict:
    data = {
        "title": "Rock Night",
        "description": "Live music under the stars",
        "venue": "Open Air Theatre",
        "starts_at": future(),
        "categories": [
            {"name": "VIP", "price_paise": 100000, "rows": 5, "seats_per_row": 10},        # 50 seats
            {"name": "General", "price_paise": 50000, "rows": 10, "seats_per_row": 10},    # 100 seats
        ],
    }
    data.update(overrides)
    return data


async def create_event(client, token, **overrides) -> dict:
    r = await client.post(EVENTS, json=payload(**overrides), headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()


async def publish(client, token, event_id) -> dict:
    r = await client.post(f"{EVENTS}/{event_id}/publish", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


async def set_seats(seat_ids, status, held_until=None) -> None:
    """Simulate what holds/orders will do on later days, by writing straight to the DB."""
    async with SessionLocal() as s:
        await s.execute(
            update(Seat).where(Seat.id.in_([uuid.UUID(i) for i in seat_ids]))
            .values(status=status, held_until=held_until)
        )
        await s.commit()


async def set_event_start(event_id, when) -> None:
    async with SessionLocal() as s:
        await s.execute(update(Event).where(Event.id == uuid.UUID(event_id)).values(starts_at=when))
        await s.commit()


# 1
async def test_create_event_generates_all_seats(client, organizer_token):
    event = await create_event(client, organizer_token)
    assert event["status"] == "draft"
    assert event["total_seats"] == 150  # 5x10 + 10x10
    assert [c["total"] for c in event["categories"]] == [50, 100]
    r = await client.get(f"{EVENTS}/{event['id']}/seats", headers=auth(organizer_token))
    assert r.status_code == 200 and len(r.json()) == 150


# 2
async def test_seat_labels_are_unique_and_continue_across_categories(client, organizer_token):
    event = await create_event(client, organizer_token)
    async with SessionLocal() as s:
        result = await s.execute(
            select(Seat.row_label, Seat.seat_number).where(Seat.event_id == uuid.UUID(event["id"]))
        )
        pairs = [(r[0], r[1]) for r in result]
    assert len(pairs) == 150 and len(set(pairs)) == 150
    labels = sorted({label for label, _ in pairs}, key=lambda x: (len(x), x))
    assert labels == [chr(ord("A") + i) for i in range(15)]  # VIP took A-E, General took F-O
    assert [row_label(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


# 3
async def test_more_than_2000_seats_rejected(client, organizer_token):
    too_big = [{"name": "Huge", "price_paise": 100, "rows": 100, "seats_per_row": 21}]  # 2,100
    r = await client.post(EVENTS, json=payload(categories=too_big), headers=auth(organizer_token))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await client.get(MY_EVENTS, headers=auth(organizer_token))).json() == []  # nothing half-created

    exactly = [{"name": "Max", "price_paise": 100, "rows": 100, "seats_per_row": 20}]  # 2,000
    r = await client.post(EVENTS, json=payload(categories=exactly), headers=auth(organizer_token))
    assert r.status_code == 201 and r.json()["total_seats"] == 2000


# 4
async def test_negative_price_rejected_but_free_is_fine(client, organizer_token):
    bad = [{"name": "VIP", "price_paise": -1, "rows": 2, "seats_per_row": 2}]
    r = await client.post(EVENTS, json=payload(categories=bad), headers=auth(organizer_token))
    assert r.status_code == 422
    free = [{"name": "Open", "price_paise": 0, "rows": 2, "seats_per_row": 2}]
    r = await client.post(EVENTS, json=payload(categories=free), headers=auth(organizer_token))
    assert r.status_code == 201


# 5
async def test_attendee_cannot_create_event(client, attendee_token):
    r = await client.post(EVENTS, json=payload(), headers=auth(attendee_token))
    assert r.status_code == 403
    assert (await client.post(EVENTS, json=payload())).status_code == 401  # not logged in at all


# 6
async def test_non_owner_cannot_edit_event(client, organizer_token, other_organizer_token):
    event = await create_event(client, organizer_token)
    url = f"{EVENTS}/{event['id']}"
    assert (await client.patch(url, json={"title": "Hijacked"}, headers=auth(other_organizer_token))).status_code == 403
    assert (await client.post(f"{url}/publish", headers=auth(other_organizer_token))).status_code == 403
    r = await client.patch(url, json={"title": "Renamed by owner"}, headers=auth(organizer_token))
    assert r.status_code == 200 and r.json()["title"] == "Renamed by owner"


# 7
async def test_draft_event_is_hidden_from_public(client, organizer_token, other_organizer_token):
    event = await create_event(client, organizer_token)
    url = f"{EVENTS}/{event['id']}"
    assert (await client.get(url)).status_code == 404
    assert (await client.get(f"{url}/seats")).status_code == 404
    assert (await client.get(url, headers=auth(other_organizer_token))).status_code == 404
    assert (await client.get(EVENTS)).json()["total"] == 0
    assert (await client.get(url, headers=auth(organizer_token))).status_code == 200  # owner can preview
    mine = await client.get(MY_EVENTS, headers=auth(organizer_token))
    assert [e["id"] for e in mine.json()] == [event["id"]]


# 8
async def test_publish_then_unpublish(client, organizer_token):
    event = await create_event(client, organizer_token)
    url = f"{EVENTS}/{event['id']}"
    assert (await publish(client, organizer_token, event["id"]))["status"] == "published"
    assert (await publish(client, organizer_token, event["id"]))["status"] == "published"  # twice is harmless
    assert (await client.get(url)).status_code == 200
    assert (await client.get(EVENTS)).json()["total"] == 1

    r = await client.post(f"{url}/unpublish", headers=auth(organizer_token))
    assert r.status_code == 200 and r.json()["status"] == "draft"
    assert (await client.get(url)).status_code == 404

    late = await create_event(client, organizer_token, title="Already started")
    await set_event_start(late["id"], datetime.now(timezone.utc) - timedelta(hours=1))
    r = await client.post(f"{EVENTS}/{late['id']}/publish", headers=auth(organizer_token))
    assert r.status_code == 409 and r.json()["error"]["code"] == "EVENT_IN_PAST"


# 9
async def test_unpublish_blocked_when_a_seat_is_sold(client, organizer_token):
    event = await create_event(client, organizer_token)
    await publish(client, organizer_token, event["id"])
    seats = (await client.get(f"{EVENTS}/{event['id']}/seats")).json()
    await set_seats([seats[0]["id"]], "sold")
    r = await client.post(f"{EVENTS}/{event['id']}/unpublish", headers=auth(organizer_token))
    assert r.status_code == 409 and r.json()["error"]["code"] == "SEATS_SOLD"
    assert (await client.get(f"{EVENTS}/{event['id']}")).status_code == 200  # still published


# 10
async def test_availability_counts_and_expired_holds(client, organizer_token):
    event = await create_event(client, organizer_token)
    await publish(client, organizer_token, event["id"])
    url = f"{EVENTS}/{event['id']}"
    vip_id = (await client.get(url)).json()["categories"][0]["id"]
    seats = (await client.get(f"{url}/seats")).json()
    vip = [s["id"] for s in seats if s["category_id"] == vip_id]
    assert len(vip) == 50

    now = datetime.now(timezone.utc)
    await set_seats(vip[0:2], "sold")
    await set_seats(vip[2:5], "held", held_until=now + timedelta(minutes=10))  # live holds
    await set_seats(vip[5:6], "held", held_until=now - timedelta(minutes=1))   # expired, not yet swept

    detail = (await client.get(url)).json()
    vip_stats, general_stats = detail["categories"]
    assert (vip_stats["total"], vip_stats["available"], vip_stats["held"], vip_stats["sold"]) == (50, 45, 3, 2)
    assert (general_stats["total"], general_stats["available"], general_stats["held"], general_stats["sold"]) == (100, 100, 0, 0)
    assert detail["available_seats"] == 145

    by_id = {s["id"]: s["status"] for s in (await client.get(f"{url}/seats")).json()}
    assert by_id[vip[0]] == "sold" and by_id[vip[2]] == "held" and by_id[vip[5]] == "available"


# 11
async def test_search_and_pagination(client, organizer_token):
    ids = []
    for i, title in enumerate(["Rock Night", "Jazz Evening", "Rock Revival", "Comedy Show", "Tech Talk"]):
        e = await create_event(client, organizer_token, title=title, starts_at=future(days=10 + i))
        await publish(client, organizer_token, e["id"])
        ids.append(e["id"])

    page1 = (await client.get(EVENTS, params={"page": 1, "page_size": 2})).json()
    assert page1["total"] == 5
    assert [e["title"] for e in page1["items"]] == ["Rock Night", "Jazz Evening"]  # soonest first
    page3 = (await client.get(EVENTS, params={"page": 3, "page_size": 2})).json()
    assert [e["title"] for e in page3["items"]] == ["Tech Talk"]

    assert (await client.get(EVENTS, params={"q": "rock"})).json()["total"] == 2  # case-insensitive
    assert (await client.get(EVENTS, params={"q": "%"})).json()["total"] == 0     # % is not a wildcard
    assert (await client.get(EVENTS, params={"page_size": 0})).status_code == 422
    assert (await client.get(EVENTS, params={"page_size": 500})).status_code == 422

    await set_event_start(ids[4], datetime.now(timezone.utc) - timedelta(days=1))
    assert (await client.get(EVENTS)).json()["total"] == 4  # past events disappear


# 12
async def test_layout_locked_once_a_seat_is_held(client, organizer_token):
    event = await create_event(client, organizer_token)
    url = f"{EVENTS}/{event['id']}"
    small = [{"name": "Only", "price_paise": 20000, "rows": 2, "seats_per_row": 5}]

    r = await client.patch(url, json={"categories": small}, headers=auth(organizer_token))
    assert r.status_code == 200 and r.json()["total_seats"] == 10  # layout can change while all seats are free
    seats = (await client.get(f"{url}/seats", headers=auth(organizer_token))).json()
    assert len(seats) == 10

    await set_seats([seats[0]["id"]], "held", held_until=datetime.now(timezone.utc) + timedelta(minutes=10))
    r = await client.patch(url, json={"categories": small}, headers=auth(organizer_token))
    assert r.status_code == 409 and r.json()["error"]["code"] == "LAYOUT_LOCKED"

    r = await client.patch(url, json={"title": "New title"}, headers=auth(organizer_token))
    assert r.status_code == 200 and r.json()["title"] == "New title"  # non-layout edits still work