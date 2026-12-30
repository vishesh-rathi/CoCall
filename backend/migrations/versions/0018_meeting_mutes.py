"""A meeting's voice and chat mutes are kept with it, so a restart mid-call doesn't undo them

Before this, mutes lived in the backend process alone (security review F5).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("voice_muted", "chat_muted"):
        op.add_column(
            "meetings",
            sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    for column in ("voice_muted", "chat_muted"):
        op.drop_column("meetings", column)
