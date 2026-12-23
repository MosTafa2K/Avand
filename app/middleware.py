import logging
import re
import time
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.core.logging import request_id_var
from app.core.metrics import LATENCY, REQUESTS

logger = logging.getLogger(__name__)
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else str(uuid4())
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            response.headers["response-time"] = f"{time.perf_counter() - started:.4f}s"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        finally:
            elapsed = time.perf_counter() - started
            # The route template keeps metric labels bounded (no raw UUIDs).
            route = getattr(request.scope.get("route"), "path", "unmatched")
            REQUESTS.labels(request.method, route, str(status_code)).inc()
            LATENCY.labels(request.method, route).observe(elapsed)
            level = logging.ERROR if status_code >= 500 else logging.INFO
            logger.log(
                level, "%s %s %s %.3fs", request.method, request.url.path, status_code, elapsed
            )
            request_id_var.reset(token)
