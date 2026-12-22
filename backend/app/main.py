import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, dev, events, health, holds, me, orders, organizer, webhooks,tickets, dashboard 
from app.worker import reconciler_loop, sweeper_loop                                    
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging
from app.core.middleware import request_context
from app.core.redis import redis_client
from app.db.session import engine
from app.services.payment_gateway import get_gateway
from app.worker import sweeper_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    log = logging.getLogger("app")
    settings = get_settings()
    gateway = get_gateway()  # fail fast if PAYMENT_GATEWAY=razorpay but the keys are missing
    log.info("starting up (payment gateway: %s)", gateway.name)
    if settings.env == "production" and gateway.name == "fake":
        log.warning("production is running with the FAKE payment gateway")
    tasks = []
    if settings.run_background_jobs:
        tasks = [asyncio.create_task(sweeper_loop()), asyncio.create_task(reconciler_loop())]
    yield
    for t in tasks:
        t.cancel()
    for t in tasks:
        with contextlib.suppress(asyncio.CancelledError):
            await t 
    await redis_client.aclose()
    await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(title="Event Ticketing API", lifespan=lifespan)
    app.middleware("http")(request_context)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(organizer.router)
    app.include_router(events.router)
    app.include_router(holds.router)
    app.include_router(orders.router)
    app.include_router(webhooks.router)
    app.include_router(tickets.router)
    app.include_router(dashboard.router)
    if settings.payment_gateway == "fake" and settings.env != "production":
        app.include_router(dev.router)  # the fake-pay endpoint exists ONLY here
    return app


app = create_app()