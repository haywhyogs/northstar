"""Client for the Markets team's fx-rates API, and currency conversion.

fx-rates is another team's service: calls are short (timeout), carry the correlation ID, and fail with a clear
error. Payments in a single currency never call it, so they keep working when fx-rates is down.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from northstar_payments.common.config import get_settings
from northstar_payments.common.logging import correlation_id_var

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 2.0


class FxUnavailable(Exception):
    """fx-rates is not configured, not reachable, or returned an error."""


class FxRateNotFound(Exception):
    """fx-rates has no rate for this currency pair."""


@dataclass(frozen=True)
class FxRate:
    base: str
    quote: str
    rate: Decimal
    as_of: str


def _get(path: str):
    base_url = get_settings().fx_rates_url
    if not base_url:
        raise FxUnavailable("FX_RATES_URL is not set")
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        headers={"Accept": "application/json", "X-Correlation-ID": correlation_id_var.get() or ""},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise FxRateNotFound(path) from error
        logger.warning("fx-rates error", extra={"fields": {"path": path, "status_code": error.code}})
        raise FxUnavailable(f"fx-rates returned {error.code}") from error
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        logger.warning("fx-rates unreachable", extra={"fields": {"path": path, "error": str(error)}})
        raise FxUnavailable(str(error)) from error


def _to_rate(body: dict) -> FxRate:
    return FxRate(body["base"], body["quote"], Decimal(body["rate"]), body["as_of"])


def get_rate(base: str, quote: str) -> FxRate:
    path = f"/rates/{urllib.parse.quote(base)}/{urllib.parse.quote(quote)}"
    return _to_rate(_get(path))


def rates_from(base: str) -> list[FxRate]:
    return [_to_rate(item) for item in _get(f"/rates?base={urllib.parse.quote(base)}")]


def convert_cents(amount_cents: int, rate: Decimal) -> int:
    """Converted amount in whole cents, rounded half-to-even (banker's rounding)."""
    return int((Decimal(amount_cents) * rate).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
