"""Database: the rates table, its synthetic seed data, and a passwordless connection to Azure SQL.

Settings come from environment variables (the platform fills them in):
  DB_AUTH    entra (Azure SQL, workload identity) | local (in-memory SQLite, for tests and local runs)
  DB_SERVER, DB_PORT, DB_NAME   where the database is (entra only)
"""

import logging
import os
import struct
import threading
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import (
    Column,
    DateTime,
    Engine,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    event,
    func,
    insert,
    select,
)
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

logger = logging.getLogger("fx_rates.db")

metadata = MetaData()
rates = Table(
    "rates",
    metadata,
    Column("base", String(3), primary_key=True),
    Column("quote", String(3), primary_key=True),
    Column("rate", Numeric(18, 6), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
)

# SYNTHETIC values for a demo. Not market data; never use them for anything real.
SEED_RATES: dict[tuple[str, str], str] = {
    ("USD", "CAD"): "1.370000",
    ("EUR", "CAD"): "1.490000",
    ("USD", "EUR"): "0.920000",
    ("USD", "GBP"): "0.790000",
    ("USD", "JPY"): "151.200000",
    ("USD", "NGN"): "1520.000000",
    ("EUR", "GBP"): "0.860000",
    ("GBP", "CAD"): "1.730000",
}

# ODBC option number for "here is an access token instead of a password" (Microsoft's driver).
SQL_COPT_SS_ACCESS_TOKEN = 1256
SQL_TOKEN_SCOPE = "https://database.windows.net/.default"


def _sql_access_token() -> bytes:
    """An Entra ID token for Azure SQL, packed the way the ODBC driver expects (length + UTF-16 text)."""
    token = _credential().get_token(SQL_TOKEN_SCOPE).token.encode("utf-16-le")
    return struct.pack(f"<I{len(token)}s", len(token), token)


@lru_cache
def _credential():
    from azure.identity import DefaultAzureCredential  # reads the pod's workload identity variables

    return DefaultAzureCredential()


@lru_cache
def get_engine() -> Engine:
    auth = os.environ.get("DB_AUTH", "local")
    if auth == "local":
        # One shared in-memory database for the whole process.
        return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if auth != "entra":
        raise RuntimeError(f"DB_AUTH must be 'entra' or 'local', not {auth!r}")
    url = URL.create(
        "mssql+pyodbc",
        host=os.environ["DB_SERVER"],
        port=int(os.environ.get("DB_PORT", "1433")),
        database=os.environ["DB_NAME"],
        query={"driver": "ODBC Driver 18 for SQL Server", "Encrypt": "yes", "TrustServerCertificate": "no"},
    )
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "do_connect")
    def _provide_token(dialect, conn_rec, cargs, cparams):
        # No username in the URL makes SQLAlchemy add Trusted_Connection=Yes, which the driver refuses with a token.
        cargs[0] = cargs[0].replace(";Trusted_Connection=Yes", "")
        cparams["attrs_before"] = {SQL_COPT_SS_ACCESS_TOKEN: _sql_access_token()}

    return engine


_schema_ready = False
_schema_lock = threading.Lock()


def ensure_schema() -> None:
    """Create the table and seed it, once per process. Safe to run in several pods at the same time.

    Called from the readiness check rather than at startup: a paused serverless database can take a minute to
    wake, and until then the pod is simply 'not ready' instead of crashing and restarting.
    """
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        engine = get_engine()
        metadata.create_all(engine, checkfirst=True)
        with engine.begin() as conn:
            if conn.execute(select(func.count()).select_from(rates)).scalar_one() == 0:
                now = datetime.now(UTC)
                try:
                    conn.execute(
                        insert(rates),
                        [
                            {"base": b, "quote": q, "rate": Decimal(r), "as_of": now}
                            for (b, q), r in SEED_RATES.items()
                        ],
                    )
                    logger.info("seeded synthetic rates", extra={"fields": {"count": len(SEED_RATES)}})
                except IntegrityError:
                    logger.info("another pod seeded the rates first")
        _schema_ready = True
