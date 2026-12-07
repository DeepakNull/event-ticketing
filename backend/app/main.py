import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health, me, organizer, auth, events
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging
from app.core.middleware import request_context
from app.core.redis import redis_client
from app.db.session import engine



@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.getLogger("app").info("starting up")
    yield 
    await redis_client.aclose() 
    await engine.dispose() 
    

def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(title="Event Ticketing API", lifespan=lifespan)
    app.middleware("http")(request_context)
    app.add_middleware(  # added last = outermost, so even error responses get CORS headers
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(me.router)
    app.include_router(organizer.router)
    app.include_router(auth.router)
    app.include_router(events.router)
    return app


app = create_app() 