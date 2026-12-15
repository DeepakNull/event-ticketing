import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import redis.exceptions
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.redis import redis_client
from app.db.session import SessionLocal
from app.models import Hold, Seat
from app.services import seat_gate
from app.services.holds import release_expired_holds
from tests.helpers import EVENTS, HOLDS, age_hold, auth, create_event, publish, set_event_start


# ---------------------------------------------------------------- helpers
async def make_event(client, token, **overrides):
    event = await create_event(client, token, **overrides)
    await publish(client, token, event["id"])
    seats = (await client.get(f"{EVENTS}/{event['id']}/seats")).json()
    return event, seats  # seats[0] is the first VIP seat


async def hold(client, event_id, user, seat_ids):
    return await client.post(
        f"{EVENTS}/{event_id}/holds", json={"seat_ids": seat_ids}, headers=user["headers"]
    )


async def fire(client, event_id, users, seat_id):
    return await asyncio.gather(*[hold(client, event_id, u, [seat_id]) for u in users])


async def redis_keys() -> list:
    return await redis_client.keys("seat_hold:*")


async def seat_statuses(client, event_id) -> dict:
    return {s["id"]: s["status"] for s in (await client.get(f"{EVENTS}/{event_id}/seats")).json()}


async def db_seat(seat_id: str) -> Seat:
    async with SessionLocal() as s:
        return await s.get(Seat, uuid.UUID(seat_id))


async def db_hold(hold_id: str) -> Hold:
    async with SessionLocal() as s:
        return await s.get(Hold, uuid.UUID(hold_id))


async def count(model, *conditions) -> int:
    async with SessionLocal() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*conditions))


# ---------------------------------------------------------------- 1
async def test_second_user_cannot_take_a_held_seat(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    seat = seats[0]
    a, b = await make_users(2)

    r = await hold(client, event["id"], a, [seat["id"]])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "active"
    assert 0 < body["seconds_left"] <= get_settings().hold_ttl_seconds
    assert body["total_paise"] == 100000  # VIP price from helpers.payload
    assert [s["id"] for s in body["seats"]] == [seat["id"]]

    r = await hold(client, event["id"], b, [seat["id"]])
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "SEATS_UNAVAILABLE"
    assert err["details"]["seat_ids"] == [seat["id"]]


# ---------------------------------------------------------------- 2
async def test_50_concurrent_holds_on_one_seat_produce_exactly_one_success(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    users = await make_users(50)

    results = await fire(client, event["id"], users, seats[0]["id"])
    codes = [r.status_code for r in results]

    assert codes.count(201) == 1 and codes.count(409) == 49, codes
    assert await count(Hold, Hold.status == "active") == 1
    assert await count(Seat, Seat.status == "held") == 1
    assert len(await redis_keys()) == 1  # losers left nothing behind


# ---------------------------------------------------------------- 3
async def test_overlapping_multi_seat_holds_do_not_deadlock_and_are_all_or_nothing(
    client, organizer_token, make_users, monkeypatch
):
    event, seats = await make_event(client, organizer_token)
    s1, s2, s3 = (s["id"] for s in seats[:3])
    a, b = await make_users(2)

    for gate_on in (True, False):  # with the Redis gate, and with Postgres alone
        monkeypatch.setattr(get_settings(), "redis_gate_enabled", gate_on)
        for _ in range(10):
            for seats_a, seats_b in (([s1, s2], [s2, s3]), ([s1, s2], [s2, s1])):
                ra, rb = await asyncio.gather(
                    hold(client, event["id"], a, seats_a),
                    hold(client, event["id"], b, seats_b),
                )
                assert sorted([ra.status_code, rb.status_code]) == [201, 409], (ra.text, rb.text)

                if ra.status_code == 201:
                    winner, win_seats, lose_seats, winner_resp = a, seats_a, seats_b, ra
                else:
                    winner, win_seats, lose_seats, winner_resp = b, seats_b, seats_a, rb

                statuses = await seat_statuses(client, event["id"])
                for seat_id in win_seats:
                    assert statuses[seat_id] == "held"
                for seat_id in set(lose_seats) - set(win_seats):  # all-or-nothing: loser took nothing
                    assert statuses[seat_id] == "available"
                assert len(await redis_keys()) == (len(win_seats) if gate_on else 0)

                r = await client.delete(f"{HOLDS}/{winner_resp.json()['id']}", headers=winner["headers"])
                assert r.status_code == 204


# ---------------------------------------------------------------- 4
async def test_expired_hold_is_reclaimed_without_the_sweeper(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    seat_id = seats[0]["id"]
    a, b = await make_users(2)

    r = await hold(client, event["id"], a, [seat_id])
    assert r.status_code == 201
    hold_a = r.json()["id"]
    await age_hold(hold_a)  # A's hold is now past its expiry...
    await redis_client.delete(seat_gate.seat_key(event["id"], seat_id))  # ...and so is its Redis TTL

    r = await hold(client, event["id"], b, [seat_id])  # no sweeper has run
    assert r.status_code == 201, r.text
    hold_b = r.json()["id"]
    assert str((await db_seat(seat_id)).hold_id) == hold_b

    # now the sweeper finally runs: it expires A's old hold but must NOT free B's seat
    assert await release_expired_holds() == 1
    assert (await db_hold(hold_a)).status == "expired"
    seat = await db_seat(seat_id)
    assert seat.status == "held" and str(seat.hold_id) == hold_b
    assert len(await redis_keys()) == 1


# ---------------------------------------------------------------- 5
async def test_sweeper_frees_seats_and_clears_redis_keys(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    old_seat, fresh_seat = seats[0]["id"], seats[1]["id"]
    a, b = await make_users(2)

    hold_a = (await hold(client, event["id"], a, [old_seat])).json()["id"]
    hold_b = (await hold(client, event["id"], b, [fresh_seat])).json()["id"]
    await age_hold(hold_a)  # the Redis key for old_seat is still there

    assert await release_expired_holds() == 1

    assert (await db_hold(hold_a)).status == "expired"
    freed = await db_seat(old_seat)
    assert freed.status == "available" and freed.hold_id is None and freed.held_until is None
    assert await redis_client.exists(seat_gate.seat_key(event["id"], old_seat)) == 0

    assert (await db_hold(hold_b)).status == "active"  # the fresh hold is untouched
    assert (await db_seat(fresh_seat)).status == "held"
    assert await redis_client.exists(seat_gate.seat_key(event["id"], fresh_seat)) == 1

    assert await release_expired_holds() == 0  # nothing left to do


# ---------------------------------------------------------------- 6
async def test_same_guarantees_with_redis_disabled_or_down(client, organizer_token, make_users, monkeypatch):
    event, seats = await make_event(client, organizer_token)
    users = await make_users(51)

    monkeypatch.setattr(get_settings(), "redis_gate_enabled", False)
    results = await fire(client, event["id"], users[:50], seats[0]["id"])
    codes = [r.status_code for r in results]
    assert codes.count(201) == 1 and codes.count(409) == 49, codes
    assert await redis_keys() == []  # proves the gate really was off

    monkeypatch.setattr(get_settings(), "redis_gate_enabled", True)

    async def redis_is_down(*args, **kwargs):
        raise redis.exceptions.ConnectionError("down")

    monkeypatch.setattr(seat_gate, "acquire", redis_is_down)
    r = await hold(client, event["id"], users[50], [seats[1]["id"]])
    assert r.status_code == 201, r.text  # Redis down: warning logged, Postgres decides
    assert await redis_keys() == []


# ---------------------------------------------------------------- 7
async def test_limits_and_validation(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    ids = [s["id"] for s in seats]
    u, = await make_users(1)
    eid = event["id"]

    assert (await hold(client, eid, u, ids[:7])).status_code == 422   # more than 6
    assert (await hold(client, eid, u, [])).status_code == 422         # none
    assert (await hold(client, eid, u, [ids[0], ids[0]])).status_code == 422  # duplicate

    _, other_seats = await make_event(client, organizer_token, title="Other event")
    r = await hold(client, eid, u, [other_seats[0]["id"]])             # another event's seat
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_SEATS"
    r = await hold(client, eid, u, [str(uuid.uuid4())])                # seat that doesn't exist
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_SEATS"
    assert await redis_keys() == []                                    # rejected requests leave no keys

    draft = await create_event(client, organizer_token, title="Draft")  # never published
    draft_seats = (await client.get(f"{EVENTS}/{draft['id']}/seats", headers=auth(organizer_token))).json()
    r = await hold(client, draft["id"], u, [draft_seats[0]["id"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "EVENT_NOT_ON_SALE"

    past, past_seats = await make_event(client, organizer_token, title="Already started")
    await set_event_start(past["id"], datetime.now(timezone.utc) - timedelta(hours=1))
    r = await hold(client, past["id"], u, [past_seats[0]["id"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "EVENT_NOT_ON_SALE"

    assert (await hold(client, str(uuid.uuid4()), u, [ids[0]])).status_code == 404  # no such event
    r = await client.post(f"{EVENTS}/{eid}/holds", json={"seat_ids": [ids[0]]})     # no token
    assert r.status_code == 401

    first = await hold(client, eid, u, [ids[0]])
    assert first.status_code == 201
    second = await hold(client, eid, u, [ids[1]])  # one active hold per user per event
    assert second.status_code == 409
    err = second.json()["error"]
    assert err["code"] == "ACTIVE_HOLD_EXISTS"
    assert err["details"]["hold_id"] == first.json()["id"]


# ---------------------------------------------------------------- 8
async def test_release_is_owner_only_and_frees_the_seat(client, organizer_token, make_users):
    event, seats = await make_event(client, organizer_token)
    seat_id = seats[0]["id"]
    a, b = await make_users(2)

    hold_id = (await hold(client, event["id"], a, [seat_id])).json()["id"]
    url = f"{HOLDS}/{hold_id}"

    assert (await client.get(url, headers=a["headers"])).status_code == 200
    assert (await client.get(url, headers=b["headers"])).status_code == 403
    assert (await client.delete(url, headers=b["headers"])).status_code == 403
    assert (await seat_statuses(client, event["id"]))[seat_id] == "held"  # B's attempt changed nothing

    assert (await client.delete(url, headers=a["headers"])).status_code == 204
    assert (await seat_statuses(client, event["id"]))[seat_id] == "available"
    assert await redis_keys() == []
    assert (await client.delete(url, headers=a["headers"])).status_code == 204  # idempotent
    assert (await client.get(url, headers=a["headers"])).json()["status"] == "released"

    r = await hold(client, event["id"], b, [seat_id])  # bookable again
    assert r.status_code == 201