"""fx-rates API. Start: uvicorn fx_rates.main:app --host 0.0.0.0 --port 8000

GET /rates                 every synthetic rate
GET /rates/{base}/{quote}  one rate, e.g. /rates/USD/CAD
GET /health/live           the process is running
GET /health/ready          the database is reachable (and the table exists)
"""

import json
import logging
import os
import sys
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException, Request, Response, status
from sqlalchemy import select

from fx_rates.db import ensure_schema, get_engine, rates

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class JsonFormatter(logging.Formatter):
    """One JSON object per log line, so Log Analytics can search the fields (ContainerLogV2.LogMessage)."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if correlation_id := correlation_id_var.get():
            entry["correlation_id"] = correlation_id
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.getLogger().handlers = [handler]
logging.getLogger().setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
logger = logging.getLogger("fx_rates.api")

app = FastAPI(title="fx-rates (synthetic data)", version="0.1.0")


@app.middleware("http")
async def correlation_and_access_log(request: Request, call_next) -> Response:
    """Give every request a correlation ID (or reuse the caller's) and log one JSON line per request."""
    incoming = request.headers.get("X-Correlation-ID", "")
    token = correlation_id_var.set(incoming if 0 < len(incoming) <= 64 else str(uuid.uuid4()))
    started = time.perf_counter()
    try:
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id_var.get() or ""
        logger.info(
            "request",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )
        return response
    finally:
        correlation_id_var.reset(token)


def _as_dict(row) -> dict[str, object]:
    return {
        "base": row.base,
        "quote": row.quote,
        "rate": str(row.rate),
        "as_of": row.as_of.isoformat(),
        "synthetic": True,  # say it on every answer: this is demo data
    }


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(response: Response) -> dict[str, str]:
    try:
        ensure_schema()
        return {"status": "ready"}
    except Exception:
        logger.exception("readiness check failed")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "database unavailable"}


@app.get("/rates", tags=["rates"])
def list_rates() -> list[dict[str, object]]:
    ensure_schema()
    with get_engine().connect() as conn:
        rows = conn.execute(select(rates).order_by(rates.c.base, rates.c.quote)).all()
    return [_as_dict(r) for r in rows]


@app.get("/rates/{base}/{quote}", tags=["rates"])
def get_rate(base: str, quote: str) -> dict[str, object]:
    ensure_schema()
    with get_engine().connect() as conn:
        row = conn.execute(
            select(rates).where(rates.c.base == base.upper(), rates.c.quote == quote.upper())
        ).first()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"No synthetic rate for {base.upper()}/{quote.upper()}"
        )
    return _as_dict(row)
