"""Delegates the Owner removed stay known, so joining the call again doesn't let them back in.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "meeting_delegates",
        sa.Column("removed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_meetings_call_key_active",
        "meetings",
        ["call_key"],
        postgresql_where=sa.text(
            "deleted_at IS NULL AND status IN ('created', 'joining', 'in_call')"
        ),
    )


def downgrade() -> None:
    op.drop_index("ix_meetings_call_key_active", "meetings")
    # Without the column a removed Delegate's row would grant access again.
    op.execute("DELETE FROM meeting_delegates WHERE removed")
    op.drop_column("meeting_delegates", "removed")
