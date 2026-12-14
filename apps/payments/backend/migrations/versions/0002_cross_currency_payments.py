"""Cross-currency payments: store what the recipient receives and the rate used

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13

Existing payments are same-currency, so they are backfilled with credit = amount and no rate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("credit_amount_cents", sa.BigInteger(), nullable=True))
    op.add_column("payments", sa.Column("credit_currency", sa.CHAR(3), nullable=True))
    op.add_column("payments", sa.Column("fx_rate", sa.Numeric(18, 6), nullable=True))
    op.execute("UPDATE payments SET credit_amount_cents = amount_cents, credit_currency = currency")
    op.alter_column("payments", "credit_amount_cents", existing_type=sa.BigInteger(), nullable=False)
    op.alter_column("payments", "credit_currency", existing_type=sa.CHAR(3), nullable=False)
    op.create_check_constraint(
        op.f("ck_payments_credit_amount_positive"), "payments", "credit_amount_cents > 0"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_payments_credit_amount_positive"), "payments", type_="check")
    op.drop_column("payments", "fx_rate")
    op.drop_column("payments", "credit_currency")
    op.drop_column("payments", "credit_amount_cents")
