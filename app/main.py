import asyncio
import hmac
import logging
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.router import api_router
from app.core.cache import close_redis
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db import session_factory
from app.middleware import RequestContextMiddleware
from app.services.orders import OrderService

logger = logging.getLogger(__name__)


async def _maintenance(interval: int) -> None:
    """Release stock held by unpaid orders. Safe to run in several processes."""
    while True:
        await asyncio.sleep(interval)
        try:
            async with session_factory() as session:
                expired = await OrderService(session).expire_unpaid()
            if expired:
                logger.info("expired %d unpaid orders", expired)
        except Exception:
            logger.exception("order expiry task failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    task = None
    if settings.order_expiry_check_seconds:
        task = asyncio.create_task(_maintenance(settings.order_expiry_check_seconds))
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    await close_redis()
    await app.state.http_client.aclose()


settings = get_settings()
configure_logging(settings)
docs_enabled = not settings.is_production
app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if docs_enabled else None,
    openapi_url="/openapi.json" if docs_enabled else None,
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/metrics", include_in_schema=False)
async def metrics(authorization: str = Header(default="")):
    token = settings.metrics_token.get_secret_value()
    if token and not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "Unhandled exception (request_id=%s)",
        getattr(request.state, "request_id", "-"),
        exc_info=exc,
    )
    return JSONResponse(
        status_code=500, content={"code": "internal_error", "message": "Internal server error"}
    )
