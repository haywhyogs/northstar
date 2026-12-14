"""Runs against an in-memory SQLite database (DB_AUTH=local): no Azure, no Docker."""

import os

os.environ["DB_AUTH"] = "local"

from fastapi.testclient import TestClient

from fx_rates.db import SEED_RATES
from fx_rates.main import app

client = TestClient(app)


def test_live():
    assert client.get("/health/live").json() == {"status": "ok"}


def test_ready_creates_and_seeds_the_table():
    assert client.get("/health/ready").status_code == 200
    assert len(client.get("/rates").json()) == len(SEED_RATES)


def test_one_rate_is_marked_synthetic():
    body = client.get("/rates/usd/cad").json()
    assert body["base"] == "USD" and body["quote"] == "CAD"
    assert body["rate"].startswith("1.37")
    assert body["synthetic"] is True


def test_inverse_of_a_published_pair():
    body = client.get("/rates/CAD/USD").json()
    assert body["rate"] == "0.729927"  # 1 / 1.37, six decimal places
    assert body["source"] == "inverse"


def test_rates_from_one_base_include_inverses():
    quotes = {r["quote"]: r["source"] for r in client.get("/rates?base=CAD").json()}
    assert quotes == {"USD": "inverse", "EUR": "inverse", "GBP": "inverse"}


def test_unknown_pair_is_404():
    assert client.get("/rates/USD/XYZ").status_code == 404


def test_correlation_id_is_returned():
    response = client.get("/health/live", headers={"X-Correlation-ID": "test-123"})
    assert response.headers["X-Correlation-ID"] == "test-123"
