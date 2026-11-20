"""Name the meeting's bot without the vendor: recall_bot_id becomes bot_id

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("meetings", "recall_bot_id", new_column_name="bot_id")
    op.execute(
        "ALTER TABLE meetings RENAME CONSTRAINT uq_meetings_recall_bot_id TO uq_meetings_bot_id"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE meetings RENAME CONSTRAINT uq_meetings_bot_id TO uq_meetings_recall_bot_id"
    )
    op.alter_column("meetings", "bot_id", new_column_name="recall_bot_id")
