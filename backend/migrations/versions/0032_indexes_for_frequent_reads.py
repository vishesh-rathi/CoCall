"""Indexes for the reads made again and again: the Agents to follow, and an Utterance's context.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_meetings_owner_id_agent_active",
        "meetings",
        ["owner_id"],
        postgresql_where=sa.text("deleted_at IS NULL AND status IN ('joining', 'in_call')"),
    )
    op.create_index("ix_utterances_meeting_id_id", "utterances", ["meeting_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_utterances_meeting_id_id", "utterances")
    op.drop_index("ix_meetings_owner_id_agent_active", "meetings")
