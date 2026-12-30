"""Meetings may have voice (ADR 0015): a voice token addresses the Output Media page, and its
presence means voice is on

Meetings before this have no voice.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("meetings", sa.Column("voice_token", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_meetings_voice_token", "meetings", ["voice_token"])


def downgrade() -> None:
    op.drop_constraint("uq_meetings_voice_token", "meetings", type_="unique")
    op.drop_column("meetings", "voice_token")
