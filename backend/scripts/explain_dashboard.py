import asyncio
import re
import sys
import uuid

from sqlalchemy import text

from app.db.session import SessionLocal, engine
from app.services import analytics


def literal(sql: str, params: dict) -> str:
    return re.sub(r":(\w+)", lambda m: "'" + str(params[m.group(1)]).replace("'", "''") + "'", sql)


async def main(event_id: str) -> None:
    eid = uuid.UUID(event_id)
    att_sql, att_params = analytics.attendees_sql(eid, "a", page=1, page_size=25)
    jobs = [
        ("summary", analytics.SUMMARY_SQL, {"event_id": eid}),
        ("sales-by-hour", analytics.SALES_BY_HOUR_SQL, {"event_id": eid, "tz": "Asia/Kolkata"}),
        ("revenue-by-category", analytics.CATEGORY_SQL, {"event_id": eid}),
        ("attendees page 1, search 'a'", att_sql, att_params),
    ]
    async with SessionLocal() as db:
        for name, sql, params in jobs:
            plan = [row[0] for row in await db.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + literal(sql, params)))]
            took = next((line for line in plan if line.startswith("Execution Time")), "")
            print(f"\n===== {name}: {took}")
            print("\n".join(plan))
    await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m scripts.explain_dashboard <event_id>")
    asyncio.run(main(sys.argv[1]))