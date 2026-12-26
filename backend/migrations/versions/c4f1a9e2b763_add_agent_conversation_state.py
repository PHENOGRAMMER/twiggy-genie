"""Add persistent agent state to conversations."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c4f1a9e2b763"
down_revision = "b7324e8ab68f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "turn_index",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )

    op.add_column(
        "conversations",
        sa.Column(
            "agent_state",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    op.create_check_constraint(
        "valid_turn_index",
        "conversations",
        "turn_index >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "valid_turn_index",
        "conversations",
        type_="check",
    )

    op.drop_column("conversations", "agent_state")
    op.drop_column("conversations", "turn_index")
