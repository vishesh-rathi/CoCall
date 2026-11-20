"""Each meeting's Delegates, by lowercased email

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Keyed by email, not user, so an Owner can grant someone who hasn't signed in yet.
    op.create_table(
        "meeting_delegates",
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.PrimaryKeyConstraint("meeting_id", "email", name="pk_meeting_delegates"),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name="fk_meeting_delegates_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("email = lower(email)", name="ck_meeting_delegates_email_lowercase"),
    )
    op.create_index("ix_meeting_delegates_email", "meeting_delegates", ["email"])


def downgrade() -> None:
    op.drop_table("meeting_delegates")
