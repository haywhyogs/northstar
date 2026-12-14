"""fx-rates client and conversion: no network, no database."""

import io
import json
import urllib.error
from decimal import Decimal

import pytest

from northstar_payments.common import fx
from northstar_payments.common.config import get_settings


@pytest.fixture
def fx_url(monkeypatch):
    monkeypatch.setenv("FX_RATES_URL", "http://fx-rates.test:8000")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def reply(body: object):
    def fake_urlopen(request, timeout):
        fake_urlopen.request = request
        return io.BytesIO(json.dumps(body).encode())

    return fake_urlopen


def test_convert_rounds_half_to_even():
    assert fx.convert_cents(100_000, Decimal("0.729927")) == 72_993  # 729.927 -> 729.93
    assert fx.convert_cents(1, Decimal("0.5")) == 0  # 0.5 -> 0 (even)
    assert fx.convert_cents(3, Decimal("0.5")) == 2  # 1.5 -> 2 (even)


def test_get_rate_parses_and_forwards_the_correlation_id(fx_url, monkeypatch):
    fake = reply({"base": "CAD", "quote": "USD", "rate": "0.729927", "as_of": "2026-12-13T00:00:00+00:00"})
    monkeypatch.setattr(fx.urllib.request, "urlopen", fake)
    token = fx.correlation_id_var.set("corr-1")
    try:
        rate = fx.get_rate("CAD", "USD")
    finally:
        fx.correlation_id_var.reset(token)
    assert rate.rate == Decimal("0.729927")
    assert fake.request.full_url == "http://fx-rates.test:8000/rates/CAD/USD"
    assert fake.request.get_header("X-correlation-id") == "corr-1"


def test_unknown_pair_is_not_found(fx_url, monkeypatch):
    def not_found(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(fx.urllib.request, "urlopen", not_found)
    with pytest.raises(fx.FxRateNotFound):
        fx.get_rate("CAD", "XYZ")


def test_unreachable_service_is_unavailable(fx_url, monkeypatch):
    def down(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(fx.urllib.request, "urlopen", down)
    with pytest.raises(fx.FxUnavailable):
        fx.get_rate("CAD", "USD")


def test_not_configured_is_unavailable(monkeypatch):
    monkeypatch.delenv("FX_RATES_URL", raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(fx.FxUnavailable):
            fx.get_rate("CAD", "USD")
    finally:
        get_settings.cache_clear()
