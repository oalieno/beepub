import asyncio
import os
import uuid

import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.extension import _rate_limit_exceeded_handler
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import body_limits
from app.config import settings
from app.database import AsyncSessionLocal
from app.errors import ApiError, api_error_handler
from app.logging import setup_logging
from app.mcp.auth import MCPAuthGate, MCPPathNormalizer
from app.mcp.endpoint import MCPEndpoint
from app.mcp.server import mcp as mcp_server
from app.rate_limit import limiter
from app.routers import (
    admin,
    auth,
    book_content,
    book_lists,
    book_metadata,
    books,
    bookshelves,
    companion,
    device_sync,
    discover,
    highlights,
    illustrations,
    interactions,
    jobs,
    kosync,
    libraries,
    metadata,
    opds,
    opds_catalogs,
    outbound,
    reading,
    search,
    series,
    tags,
    tokens,
    works,
)
from app.services.auth import decode_token
from app.sign_in_first import SignInFirst

setup_logging(log_format=os.environ.get("LOG_FORMAT", "console"))

app = FastAPI(title="BeePub API", version="1.0.0")

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(ApiError, api_error_handler)


@app.exception_handler(RequestValidationError)
async def log_validation_error(request: Request, exc: RequestValidationError):
    """What was wrong with a request that could not be read: which field
    and why, for the first few — never the values, which are the user's,
    and which could be all of a large request.

    Logged too, as a rejected body is otherwise invisible server-side: a
    client that keeps sending one (a device resyncing a bad record) fails
    forever with nothing in the log to say which field."""

    def short(part: str | int) -> str | int:
        # (A field of a map is named by the sender; so may be a message.)
        return part[:200] if isinstance(part, str) else part

    problems = [
        {
            "type": e["type"],
            "loc": [short(part) for part in e["loc"]],
            "msg": short(e["msg"]),
        }
        for e in exc.errors()[:20]
    ]
    structlog.get_logger().warning(
        "request_validation_failed",
        errors=[
            {"loc": ".".join(str(part) for part in p["loc"]), "type": p["type"]}
            for p in problems
        ],
    )
    return JSONResponse({"detail": problems}, status_code=422)


# Resolve the real client IP from X-Forwarded-For. Without this,
# request.client.host is always the nginx container IP, so the login/register
# rate limits shared ONE bucket across all clients (no per-attacker
# isolation, and one user could lock everyone out). Trusting all peers is
# safe here: the backend port is not published — it is only reachable
# through nginx on the internal docker network.
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=["*"])

# The middlewares run in the reverse of the order they are added in. This
# one has to be inside CORSMiddleware (added further down), or the app
# could not read its answer — which rules out FastAPI(max_body_size=...).
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=body_limits.DEFAULT)
# Outside the limit: an upload whose login has run out has to hear that it
# did (401, and the client renews it), not that it is too large.
app.add_middleware(SignInFirst)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        ctx = {
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
        }

        # Extract user_id from JWT (Authorization header or cookie)
        jwt_token = None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            jwt_token = auth_header[7:]
        else:
            jwt_token = request.cookies.get("token")
        if jwt_token:
            payload = decode_token(jwt_token)
            if payload and payload.get("sub"):
                ctx["user_id"] = payload["sub"]

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(**ctx)

        logger = structlog.get_logger()
        logger.info("request_started")

        response: Response = await call_next(request)

        logger.info("request_finished", status_code=response.status_code)
        structlog.contextvars.clear_contextvars()
        return response


app.add_middleware(RequestContextMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_origin_regex=settings.cors_allowed_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # (The app, on an address of its own, reads a PDF in parts: this says
    # how long the whole is.)
    expose_headers=["Content-Range"],
)

app.include_router(auth.router)
app.include_router(libraries.router)
# These share the /api/books prefix. The first four go ahead of
# books.router: they have paths that are fixed words ("/me", "/random",
# "/grouped", "/metadata-search") where it has "/{book_id}".
app.include_router(reading.router)
app.include_router(discover.router)
app.include_router(book_lists.router)
app.include_router(book_metadata.router)
app.include_router(books.router)
app.include_router(book_content.router)
app.include_router(metadata.router)
# /opds is the e-reader convention (nginx routes it to the backend);
# /api/opds is kept as an alias and hidden from the OpenAPI schema to
# avoid duplicate operation ids.
app.include_router(opds.router, prefix="/opds")
app.include_router(opds.router, prefix="/api/opds", include_in_schema=False)
# KOReader progress sync: custom sync server URL = https://<host>/kosync
app.include_router(opds_catalogs.router)
app.include_router(outbound.router)
app.include_router(kosync.router, prefix="/kosync")
app.include_router(interactions.router)
app.include_router(device_sync.router)
app.include_router(device_sync.activity_router)
app.include_router(bookshelves.router)
app.include_router(admin.router)
app.include_router(admin.ai_router)
app.include_router(highlights.router)
app.include_router(illustrations.router)
app.include_router(tags.router)
app.include_router(companion.router)
app.include_router(search.router)
app.include_router(jobs.router)
app.include_router(works.router)
app.include_router(series.router)
app.include_router(tokens.router)

# MCP (read-only AI access) — bearer API tokens only, never cookies.
mcp_endpoint = MCPEndpoint(mcp_server)
app.mount("/mcp", MCPAuthGate(mcp_endpoint))
app.add_middleware(MCPPathNormalizer)


# The oldest app (its version in the App Store) that works with this
# server. Raised only when the API changes so that older apps no longer
# work, which is to be avoided: apps are updated by their users, servers by
# their owners, and neither waits for the other. The app has the same for
# servers: MIN_SERVER_VERSION in frontend/src/lib/services/versions.ts.
MIN_APP_VERSION = "1.0"


@app.get("/api/health")
async def health():
    """The server answers. (Clients use this to tell "offline" from
    "online" — it stays cheap and says nothing about what is behind it —
    and the app, to tell whether the two versions go together.)"""
    return {
        "status": "ok",
        "version": settings.app_version,
        "min_app_version": MIN_APP_VERSION,
    }


@app.get("/api/health/ready")
async def ready(response: Response):
    """The server and what it depends on: the database and the queue.
    503 when either cannot be reached — what a container health check or
    a monitor should ask."""

    async def database() -> bool:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
        return True

    async def queue() -> bool:
        client = aioredis.from_url(settings.redis_url)
        try:
            return bool(await client.ping())
        finally:
            await client.aclose()

    async def reachable(check) -> bool:
        try:
            return await asyncio.wait_for(check(), timeout=3)
        except Exception:
            return False

    ok_database, ok_queue = await asyncio.gather(reachable(database), reachable(queue))
    if not (ok_database and ok_queue):
        response.status_code = 503
    return {
        "status": "ok" if ok_database and ok_queue else "unavailable",
        "database": ok_database,
        "queue": ok_queue,
    }
