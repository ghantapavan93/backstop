"""FastAPI application."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from backstop import __version__
from backstop.api import (
    admin,
    assets,
    audit,
    contracts_metrics,
    evidence,
    meta,
    ops,
    readiness,
    review,
    rules,
    runs,
    sandbox,
)
from backstop.config import get_settings
from backstop.core.audit import AuditChainBusy
from backstop.db import init_schema, is_database_busy, write_intent
from backstop.logging_setup import RequestIdMiddleware, configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    settings = get_settings()
    settings.user_table()  # fail fast on a malformed BACKSTOP_USERS
    if settings.uses_default_credentials():
        logging.getLogger("backstop").warning(
            "BACKSTOP_USERS still has the demo accounts (password == username). "
            "Fine for the prototype; set BACKSTOP_USERS before exposing this anywhere."
        )
    init_schema()
    yield


app = FastAPI(
    title="Backstop",
    version=__version__,
    description="Rules → contracts → evidence for sales-AI workflows. Prototype; synthetic data.",
    lifespan=lifespan,
)
app.add_middleware(RequestIdMiddleware)


@app.middleware("http")
async def mark_write_requests(request: Request, call_next):
    """A request that may write takes SQLite's write lock up front (db.py, write_intent)."""
    token = write_intent.set(request.method not in ("GET", "HEAD", "OPTIONS"))
    try:
        return await call_next(request)
    finally:
        write_intent.reset(token)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


def _busy(request: Request) -> JSONResponse:
    logging.getLogger("backstop.http").warning("database busy", extra={"method": request.method,
                                                                         "path": request.url.path})
    return JSONResponse(status_code=503, headers={"Retry-After": "5"},
                        content={"detail": "the database is busy with another write and this request did not "
                                           "complete; try again in a few seconds"})


@app.exception_handler(OperationalError)
async def database_busy(request: Request, exc: OperationalError):
    """SQLite's single write lock stayed taken past the busy timeout (db.py): a retryable
    503 that says so, not a 500 with a driver traceback. Anything else stays a 500."""
    if not is_database_busy(exc):
        raise exc
    return _busy(request)


@app.exception_handler(AuditChainBusy)
async def audit_chain_busy(request: Request, exc: AuditChainBusy):
    return _busy(request)


# ops first: /rules/{code}/sources and /prompts/diff must win over the generic routes.
for router in (meta.router, audit.router, ops.router, rules.router, assets.router, runs.router, review.router, evidence.router,
               sandbox.router, contracts_metrics.router, readiness.router, admin.router):
    app.include_router(router, prefix="/api")
