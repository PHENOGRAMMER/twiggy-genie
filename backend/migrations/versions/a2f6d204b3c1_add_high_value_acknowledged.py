"""add high-value acknowledgement to order confirmations

Revision ID: a2f6d204b3c1
Revises: 699edaad893f
Create Date: 2026-12-24 01:12:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a2f6d204b3c1"
down_revision: Union[str, Sequence[str], None] = "699edaad893f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "order_confirmations",
        sa.Column(
            "high_value_acknowledged",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column(
        "order_confirmations",
        "high_value_acknowledged",
    )
