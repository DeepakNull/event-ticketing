
import logging
import time
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.errors import error_body
from app.core.logging import request_id_var


log = logging.getLogger("app.request")


async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex

    token = request_id_var.set(rid)
    # log.info("Request started")
    start = time.perf_counter()

    try:
        response = await call_next(request)

    except Exception:
        log.exception("unhandled error")

        response = JSONResponse(
            error_body("INTERNAL_ERROR", "Something went wrong"),
            status_code=500,
        )

    # finally:
    #     request_id_var.reset(token)

    response.headers["X-Request-ID"] = rid

    ms = (time.perf_counter() - start) * 1000

    log.info(
        "%s %s -> %s (%.0f ms)",
        request.method,
        request.url.path,
        response.status_code,
        ms,
    )
    
    request_id_var.reset(token)

    # log.info("Request completed")
    return response
