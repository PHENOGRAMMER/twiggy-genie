"""add cart budget

Revision ID: 699edaad893f
Revises: 70f1926f1a01
Create Date: 2026-12-23 16:41:42.926553

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '699edaad893f'
down_revision: Union[str, Sequence[str], None] = '70f1926f1a01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "carts",
        sa.Column("budget_paise", sa.BigInteger(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE carts AS cart
            SET budget_paise = profile.default_budget_paise
            FROM user_profiles AS profile
            WHERE profile.user_id = cart.user_id
            """
        )
    )

    op.alter_column("carts", "budget_paise", nullable=False)
    op.create_check_constraint(
        op.f("ck_carts_positive_budget"),
        "carts",
        "budget_paise > 0",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("ck_carts_positive_budget"),
        "carts",
        type_="check",
    )
    op.drop_column("carts", "budget_paise")
