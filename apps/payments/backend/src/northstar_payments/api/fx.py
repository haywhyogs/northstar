"""Exchange rates and quotes for the logged-in customer, from the Markets team's fx-rates service.

The browser only displays these. The rate used for a payment is fetched again, server-side, when the payment is
accepted, and stored on the payment (ADR-0014).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from northstar_payments.api.auth import current_customer_id
from northstar_payments.api.deps import get_own_account, get_session
from northstar_payments.api.payments import locked_rate
from northstar_payments.api.schemas import MAX_PAYMENT_CENTS, FxQuoteResponse, FxRateItem, FxRatesResponse
from northstar_payments.common import fx
from northstar_payments.common.models import Account

router = APIRouter(prefix="/fx", tags=["fx"])


@router.get("/rates", response_model=FxRatesResponse)
def my_rates(
    customer_id: uuid.UUID = Depends(current_customer_id),
    session: Session = Depends(get_session),
) -> FxRatesResponse:
    """Today's rates from the customer's account currency."""
    base = get_own_account(session, customer_id).currency
    try:
        found = fx.rates_from(base)
    except (fx.FxUnavailable, fx.FxRateNotFound) as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Exchange rates are unavailable right now"
        ) from error
    return FxRatesResponse(
        base=base, rates=[FxRateItem(currency=r.quote, rate=str(r.rate), as_of=r.as_of) for r in found]
    )


@router.get("/quote", response_model=FxQuoteResponse)
def quote(
    to_account_number: str = Query(min_length=1, max_length=12),
    amount_cents: int = Query(gt=0, le=MAX_PAYMENT_CENTS),
    customer_id: uuid.UUID = Depends(current_customer_id),
    session: Session = Depends(get_session),
) -> FxQuoteResponse:
    """What the recipient would receive if the payment were sent now."""
    sender = get_own_account(session, customer_id)
    recipient_currency = session.scalar(
        select(Account.currency).where(Account.account_number == to_account_number)
    )
    if recipient_currency is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recipient account not found")
    if recipient_currency == sender.currency:
        return FxQuoteResponse(
            send_amount_cents=amount_cents,
            send_currency=sender.currency,
            receive_amount_cents=amount_cents,
            receive_currency=recipient_currency,
            rate=None,
            as_of=None,
        )
    rate = locked_rate(sender.currency, recipient_currency)
    return FxQuoteResponse(
        send_amount_cents=amount_cents,
        send_currency=sender.currency,
        receive_amount_cents=fx.convert_cents(amount_cents, rate.rate),
        receive_currency=recipient_currency,
        rate=str(rate.rate),
        as_of=rate.as_of,
    )
