"""Which call a meeting is in, so its Owner can't send a second Agent into it; why a meeting
failed; Agents still to be recalled, kept apart from the meetings so a purge can't lose one; and
Materials the Knowledge Base still has to let go of.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Meetings from before keep no key: only those joined from now on are matched by call.
    op.add_column("meetings", sa.Column("call_key", sa.Text(), nullable=True))
    op.add_column("meetings", sa.Column("failure_reason", sa.Text(), nullable=True))
    op.create_index(
        "uq_meetings_owner_id_call_key_active",
        "meetings",
        ["owner_id", "call_key"],
        unique=True,
        postgresql_where=sa.text(
            "deleted_at IS NULL AND status IN ('created', 'joining', 'in_call')"
        ),
    )
    op.create_table(
        "agents_to_recall",
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Text(), nullable=True),
        sa.Column(
            "since", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("meeting_id", name="pk_agents_to_recall"),
    )
    op.add_column(
        "materials",
        sa.Column("withdrawal_owed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("materials", "withdrawal_owed")
    op.drop_table("agents_to_recall")
    op.drop_index("uq_meetings_owner_id_call_key_active", "meetings")
    op.drop_column("meetings", "failure_reason")
    op.drop_column("meetings", "call_key")
