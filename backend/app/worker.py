import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.holds import release_expired_holds
from app.services.reconciler import reconcile_pending_orders
from app.services.refunds import retry_pending_refunds

log = logging.getLogger("app.worker")


async def sweeper_loop() -> None:
    interval = get_settings().sweeper_interval_seconds
    log.info("sweeper started (every %ss)", interval)
    while True:
        try:
            released = await release_expired_holds()
            if released:
                log.info("sweeper expired %s hold(s)", released)
        except Exception:  
            log.exception("sweeper iteration failed")
        await asyncio.sleep(interval)


async def reconciler_loop() -> None:
    interval = get_settings().reconciler_interval_seconds
    log.info("reconciler started (every %ss)", interval)
    while True:
        try:
            stats = await reconcile_pending_orders()
            refunds_sent = await retry_pending_refunds()
            if stats["fulfilled"] or stats["lost"] or stats["expired"] or stats["errors"] or refunds_sent:
                log.info("reconciler: %s, refunds retried: %s", stats, refunds_sent)
        except Exception:
            log.exception("reconciler iteration failed")

async def run_all() -> None:
    await asyncio.gather(sweeper_loop(), reconciler_loop())


def main() -> None:
    setup_logging(get_settings().log_level)
    try:
        asyncio.run(run_all())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()