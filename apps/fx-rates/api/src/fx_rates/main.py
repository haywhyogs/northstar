"""fx-rates API. Start: uvicorn fx_rates.main:app --host 0.0.0.0 --port 8000

GET /rates                 every stored synthetic rate
GET /rates?base=CAD        every rate from one currency, including inverses of stored pairs
GET /rates/{base}/{quote}  one rate, e.g. /rates/CAD/USD (stored, or the inverse of a stored pair)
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
from decimal import ROUND_HALF_EVEN, Decimal

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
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


RATE_PLACES = Decimal("0.000001")


def _answer(base: str, quote: str, rate: Decimal, as_of, source: str) -> dict[str, object]:
    return {
        "base": base,
        "quote": quote,
        "rate": str(rate.quantize(RATE_PLACES, rounding=ROUND_HALF_EVEN)),
        "as_of": as_of.isoformat(),
        "source": source,  # "published", or "inverse" of a published pair
        "synthetic": True,
    }


def _rates_from(rows, base: str) -> dict[str, dict[str, object]]:
    """Every rate from `base`: published pairs first, then inverses of pairs quoted in `base`."""
    found: dict[str, dict[str, object]] = {}
    for row in rows:
        if row.base == base:
            found[row.quote] = _answer(base, row.quote, Decimal(row.rate), row.as_of, "published")
    for row in rows:
        if row.quote == base and row.base not in found:
            found[row.base] = _answer(base, row.base, 1 / Decimal(row.rate), row.as_of, "inverse")
    return found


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


def _all_rows():
    ensure_schema()
    with get_engine().connect() as conn:
        return conn.execute(select(rates).order_by(rates.c.base, rates.c.quote)).all()


@app.get("/rates", tags=["rates"])
def list_rates(
    base: str | None = Query(default=None, min_length=3, max_length=3),
) -> list[dict[str, object]]:
    rows = _all_rows()
    if base is None:
        return [_answer(r.base, r.quote, Decimal(r.rate), r.as_of, "published") for r in rows]
    return sorted(_rates_from(rows, base.upper()).values(), key=lambda r: str(r["quote"]))


@app.get("/rates/{base}/{quote}", tags=["rates"])
def get_rate(base: str, quote: str) -> dict[str, object]:
    base, quote = base.upper(), quote.upper()
    found = _rates_from(_all_rows(), base).get(quote)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No synthetic rate for {base}/{quote}")
    return found
