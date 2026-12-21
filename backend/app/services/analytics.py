import csv
import io
import uuid
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.session import SessionLocal
from app.schemas.dashboard import (
    AttendeePage, AttendeeRow, CategoryRow, Funnel, HourRow, RevenueByCategoryOut, SalesByHourOut, SummaryOut,
)

# "Paid at some point" = status IN ('paid', 'refund_pending', 'refunded') (the same as paid_at IS NOT NULL).
# Filtering on status lets Postgres use the (event_id, status, paid_at) index.

SUMMARY_SQL = """
SELECT
    (SELECT count(*) FROM seats WHERE event_id = :event_id) AS capacity,
    (SELECT count(*) FROM tickets WHERE event_id = :event_id AND status IN ('valid', 'used')) AS tickets_sold,
    (SELECT count(*) FROM tickets WHERE event_id = :event_id AND status = 'used') AS checked_in,
    (SELECT count(*) FROM tickets WHERE event_id = :event_id AND status = 'refunded') AS tickets_refunded,
    (SELECT COALESCE(sum(amount_paise), 0) FROM orders
       WHERE event_id = :event_id AND status IN ('paid', 'refund_pending', 'refunded')) AS gross_paise,
    (SELECT COALESCE(sum(r.amount_paise), 0) FROM refunds r JOIN orders o ON o.id = r.order_id
       WHERE o.event_id = :event_id AND o.status IN ('paid', 'refund_pending', 'refunded')
         AND r.status = 'processed') AS refunds_processed_paise,
    (SELECT COALESCE(sum(r.amount_paise), 0) FROM refunds r JOIN orders o ON o.id = r.order_id
       WHERE o.event_id = :event_id AND o.status IN ('paid', 'refund_pending', 'refunded')
         AND r.status = 'pending') AS refunds_pending_paise,
    (SELECT count(*) FROM holds WHERE event_id = :event_id) AS holds_created,
    (SELECT count(*) FROM orders WHERE event_id = :event_id) AS orders_created,
    (SELECT count(*) FROM orders WHERE event_id = :event_id
       AND status IN ('paid', 'refund_pending', 'refunded')) AS orders_paid
"""

SALES_BY_HOUR_SQL = """
WITH bounds AS (
    SELECT date_trunc('hour', min(o.paid_at), :tz) AS first_hour,
           date_trunc('hour', max(o.paid_at), :tz) AS last_hour
    FROM orders o
    WHERE o.event_id = :event_id AND o.status IN ('paid', 'refund_pending', 'refunded')
),
hours AS (                                   -- one row per hour, even hours with no sales
    SELECT generate_series(first_hour, last_hour, interval '1 hour') AS hour FROM bounds
),
sales AS (
    SELECT date_trunc('hour', o.paid_at, :tz) AS hour,
           count(DISTINCT o.id) AS orders,
           count(oi.id) AS tickets,
           sum(oi.price_paise) AS revenue_paise
    FROM orders o JOIN order_items oi ON oi.order_id = o.id
    WHERE o.event_id = :event_id AND o.status IN ('paid', 'refund_pending', 'refunded')
    GROUP BY 1
),
filled AS (
    SELECT h.hour,
           COALESCE(s.orders, 0) AS orders,
           COALESCE(s.tickets, 0) AS tickets,
           COALESCE(s.revenue_paise, 0) AS revenue_paise
    FROM hours h LEFT JOIN sales s ON s.hour = h.hour
)
SELECT hour, orders, tickets, revenue_paise,
       SUM(revenue_paise) OVER (ORDER BY hour ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumulative_revenue_paise,
       SUM(tickets) OVER (ORDER BY hour ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumulative_tickets,
       revenue_paise - LAG(revenue_paise) OVER (ORDER BY hour) AS revenue_change_paise,
       RANK() OVER (ORDER BY revenue_paise DESC) AS revenue_rank
FROM filled
ORDER BY hour
"""

CATEGORY_SQL = """
WITH capacity AS (
    SELECT c.id AS category_id, c.name, c.sort_order, c.price_paise, count(s.id) AS capacity
    FROM categories c LEFT JOIN seats s ON s.category_id = c.id
    WHERE c.event_id = :event_id
    GROUP BY c.id
),
live AS (                                    -- only tickets that still count: refunded ones drop out
    SELECT s.category_id, count(*) AS tickets, sum(oi.price_paise) AS revenue_paise
    FROM tickets t
    JOIN order_items oi ON oi.order_id = t.order_id AND oi.seat_id = t.seat_id
    JOIN seats s ON s.id = t.seat_id
    WHERE t.event_id = :event_id AND t.status IN ('valid', 'used')
    GROUP BY s.category_id
)
SELECT cap.category_id, cap.name, cap.price_paise, cap.capacity,
       COALESCE(l.tickets, 0) AS tickets_sold,
       COALESCE(l.revenue_paise, 0) AS revenue_paise,
       ROUND(100.0 * COALESCE(l.tickets, 0) / NULLIF(cap.capacity, 0), 1) AS sell_through_pct,
       ROUND(100.0 * COALESCE(l.revenue_paise, 0)
             / NULLIF(SUM(COALESCE(l.revenue_paise, 0)) OVER (), 0), 1) AS revenue_share_pct,
       RANK() OVER (ORDER BY COALESCE(l.revenue_paise, 0) DESC) AS revenue_rank
FROM capacity cap LEFT JOIN live l ON l.category_id = cap.category_id
ORDER BY cap.sort_order
"""

ATTENDEE_SELECT = """
SELECT t.id AS ticket_id, t.code AS ticket_code, t.status, t.created_at AS purchased_at,
       t.used_at AS checked_in_at, t.order_id,
       u.name AS attendee_name, u.email AS attendee_email,
       c.name AS category_name, s.row_label, s.seat_number
"""
ATTENDEE_FROM = """
FROM tickets t
JOIN users u ON u.id = t.user_id
JOIN seats s ON s.id = t.seat_id
JOIN categories c ON c.id = s.category_id
WHERE t.event_id = :event_id
"""
ATTENDEE_SEARCH = " AND (u.name ILIKE :pattern ESCAPE '!' OR u.email ILIKE :pattern ESCAPE '!' OR t.code ILIKE :pattern ESCAPE '!')"
ATTENDEE_ORDER = " ORDER BY lower(u.name), u.id, length(s.row_label), s.row_label, s.seat_number"

CSV_COLUMNS = ["ticket_code", "status", "attendee_name", "attendee_email", "category", "seat",
               "purchased_at", "checked_in_at", "order_id"]


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _like(q: str) -> str:
    # '!' is the escape character, so a search for 100% or a_b is not treated as a wildcard
    return "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


async def ensure_timezone(db: AsyncSession, tz: str) -> None:
    ok = await db.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :tz)"), {"tz": tz})
    if not ok:
        raise AppError(422, "INVALID_TIMEZONE", f"Unknown timezone: {tz}")


# ------------------------------------------------------------------ queries
async def summary(db: AsyncSession, event_id: uuid.UUID) -> SummaryOut:
    r = (await db.execute(text(SUMMARY_SQL), {"event_id": event_id})).mappings().one()
    gross, processed, pending = int(r["gross_paise"]), int(r["refunds_processed_paise"]), int(r["refunds_pending_paise"])
    return SummaryOut(
        event_id=event_id, capacity=r["capacity"], tickets_sold=r["tickets_sold"],
        sold_pct=_pct(r["tickets_sold"], r["capacity"]), checked_in=r["checked_in"],
        tickets_refunded=r["tickets_refunded"], gross_revenue_paise=gross,
        refunds_paise=processed + pending, refunds_pending_paise=pending,
        net_revenue_paise=gross - processed - pending,
        funnel=Funnel(
            holds_created=r["holds_created"], orders_created=r["orders_created"], orders_paid=r["orders_paid"],
            hold_to_order_pct=_pct(r["orders_created"], r["holds_created"]),
            order_to_paid_pct=_pct(r["orders_paid"], r["orders_created"]),
        ),
    )


async def sales_by_hour(db: AsyncSession, event_id: uuid.UUID, tz: str) -> SalesByHourOut:
    await ensure_timezone(db, tz)
    rows = (await db.execute(text(SALES_BY_HOUR_SQL), {"event_id": event_id, "tz": tz})).mappings().all()
    hours = [
        HourRow(
            hour=r["hour"], orders=r["orders"], tickets=r["tickets"], revenue_paise=int(r["revenue_paise"]),
            cumulative_revenue_paise=int(r["cumulative_revenue_paise"]), cumulative_tickets=int(r["cumulative_tickets"]),
            revenue_change_paise=None if r["revenue_change_paise"] is None else int(r["revenue_change_paise"]),
            revenue_rank=r["revenue_rank"],
        )
        for r in rows
    ]
    return SalesByHourOut(event_id=event_id, tz=tz, hours=hours)


async def revenue_by_category(db: AsyncSession, event_id: uuid.UUID) -> RevenueByCategoryOut:
    rows = (await db.execute(text(CATEGORY_SQL), {"event_id": event_id})).mappings().all()
    cats = [
        CategoryRow(
            category_id=r["category_id"], name=r["name"], price_paise=r["price_paise"], capacity=r["capacity"],
            tickets_sold=r["tickets_sold"], revenue_paise=int(r["revenue_paise"]),
            sell_through_pct=float(r["sell_through_pct"] or 0), revenue_share_pct=float(r["revenue_share_pct"] or 0),
            revenue_rank=r["revenue_rank"],
        )
        for r in rows
    ]
    return RevenueByCategoryOut(event_id=event_id, total_revenue_paise=sum(c.revenue_paise for c in cats), categories=cats)


# ------------------------------------------------------------------ attendees
def attendees_sql(event_id, q: str | None, page: int | None = None, page_size: int | None = None):
    sql, params = ATTENDEE_SELECT + ATTENDEE_FROM, {"event_id": event_id}
    if q and q.strip():
        sql += ATTENDEE_SEARCH
        params["pattern"] = _like(q.strip())
    sql += ATTENDEE_ORDER
    if page is not None:
        sql += " LIMIT :limit OFFSET :offset"
        params.update(limit=page_size, offset=(page - 1) * page_size)
    return sql, params


def _attendee(r) -> AttendeeRow:
    return AttendeeRow(
        ticket_id=r["ticket_id"], ticket_code=r["ticket_code"], status=r["status"],
        attendee_name=r["attendee_name"], attendee_email=r["attendee_email"], category_name=r["category_name"],
        seat_label=f"{r['row_label']}{r['seat_number']}", purchased_at=r["purchased_at"],
        checked_in_at=r["checked_in_at"], order_id=r["order_id"],
    )


async def attendees_page(db: AsyncSession, event_id, q: str | None, page: int, page_size: int) -> AttendeePage:
    sql, params = attendees_sql(event_id, q, page, page_size)
    rows = (await db.execute(text(sql), params)).mappings().all()
    count_sql = "SELECT count(*) " + ATTENDEE_FROM + (ATTENDEE_SEARCH if "pattern" in params else "")
    total = await db.scalar(text(count_sql), {k: v for k, v in params.items() if k in ("event_id", "pattern")})
    return AttendeePage(items=[_attendee(r) for r in rows], page=page, page_size=page_size, total=total)


def _safe_cell(value) -> str:
    """Stop CSV formula injection: Excel runs cells that start with = + - @, so we neutralise them."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


async def stream_attendees_csv(event_id, q: str | None) -> AsyncIterator[str]:
    """Streams row by row with its OWN session: the request's session may be closed before the body is sent."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    def drain() -> str:
        data = buf.getvalue()
        buf.seek(0)
        buf.truncate(0)
        return data

    writer.writerow(CSV_COLUMNS)
    yield "\ufeff" + drain()  # the BOM makes Excel read non-English names correctly
    sql, params = attendees_sql(event_id, q)
    async with SessionLocal() as db:
        result = await db.stream(text(sql), params)
        async for r in result.mappings():
            writer.writerow([_safe_cell(v) for v in (
                r["ticket_code"], r["status"], r["attendee_name"], r["attendee_email"], r["category_name"],
                f"{r['row_label']}{r['seat_number']}", r["purchased_at"].isoformat(),
                r["checked_in_at"].isoformat() if r["checked_in_at"] else "", r["order_id"],
            )])
            yield drain()