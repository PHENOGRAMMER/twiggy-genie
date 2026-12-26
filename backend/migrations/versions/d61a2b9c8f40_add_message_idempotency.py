"""Add client message idempotency keys."""

from alembic import op
import sqlalchemy as sa


revision = "d61a2b9c8f40"
down_revision = "c4f1a9e2b763"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "client_message_id",
            sa.Uuid(as_uuid=True),
            nullable=True,
        ),
    )

    op.create_index(
        "uq_messages_client_user_turn",
        "messages",
        ["client_message_id"],
        unique=True,
        postgresql_where=sa.text(
            "role = 'USER' AND client_message_id IS NOT NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_messages_client_user_turn",
        table_name="messages",
    )

    op.drop_column("messages", "client_message_id")
