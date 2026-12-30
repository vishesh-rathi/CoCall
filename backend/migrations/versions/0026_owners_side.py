"""The Owner's Side: the participants a meeting's Owner or Delegates marked as speaking for the
Owner, by the meeting bridge's participant key. Only their lines back a figure CoCall states to
the whole meeting (ADR 0016); a meeting with none marked lets anyone's but the asker's.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "meeting_owners_side",
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("participant_key", sa.String(128), nullable=False),
        sa.PrimaryKeyConstraint("meeting_id", "participant_key", name="pk_meeting_owners_side"),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name="fk_meeting_owners_side_meeting_id_meetings",
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("meeting_owners_side")
