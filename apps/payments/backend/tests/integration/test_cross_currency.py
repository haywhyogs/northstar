"""Cross-currency payments: the rate is fixed when the payment is accepted, and fx-rates being down only
affects payments that need a conversion."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from northstar_payments.common import fx
from northstar_payments.common.db import get_engine
from northstar_payments.worker import process_payment
from tests.integration.helpers import OPENING_CENTS, balance, login, make_customer

pytestmark = pytest.mark.integration

CAD_TO_USD = fx.FxRate("CAD", "USD", Decimal("0.729927"), "2026-12-13T00:00:00+00:00")


def pay(client, headers, to_account: str, cents: int):
    return client.post(
        "/payments",
        headers={**headers, "Idempotency-Key": uuid.uuid4().hex},
        json={"to_account_number": to_account, "amount_cents": cents},
    )


def fx_down(base, quote):
    raise fx.FxUnavailable("test: fx-rates is down")


def test_cad_to_usd_credits_the_converted_amount_at_the_locked_rate(client, monkeypatch) -> None:
    alice, usd_bob = make_customer("CAD"), make_customer("USD")
    monkeypatch.setattr(fx, "get_rate", lambda base, quote: CAD_TO_USD)
    headers = login(client, alice)

    quote = client.get(
        "/fx/quote",
        params={"to_account_number": usd_bob.account_number, "amount_cents": 100_000},
        headers=headers,
    )
    assert quote.status_code == 200, quote.text
    assert quote.json()["receive_amount_cents"] == 72_993

    response = pay(client, headers, usd_bob.account_number, 100_000)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["currency"], body["receive_currency"]) == ("CAD", "USD")
    assert body["receive_amount_cents"] == 72_993
    assert body["fx_rate"] == "0.729927"

    # The rate changes before the worker runs: the payment still credits the amount that was shown.
    monkeypatch.setattr(fx, "get_rate", fx_down)
    with Session(get_engine()) as session:
        assert process_payment(session, uuid.UUID(body["payment_id"])) == "completed"
    assert balance(alice.account_id) == OPENING_CENTS - 100_000
    assert balance(usd_bob.account_id) == OPENING_CENTS + 72_993


def test_fx_down_refuses_cross_currency_but_same_currency_still_works(client, monkeypatch) -> None:
    alice, cad_bob, usd_carol = make_customer("CAD"), make_customer("CAD"), make_customer("USD")
    monkeypatch.setattr(fx, "get_rate", fx_down)
    headers = login(client, alice)

    refused = pay(client, headers, usd_carol.account_number, 10_000)
    assert refused.status_code == 503
    assert balance(alice.account_id) == OPENING_CENTS  # nothing debited

    accepted = pay(client, headers, cad_bob.account_number, 10_000)
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["fx_rate"] is None
