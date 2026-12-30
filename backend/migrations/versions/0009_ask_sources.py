"""What each Ask answer rests on: what was said in the call, and which Materials

Null for answers kept before CoCall reported its sources.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("asks", sa.Column("from_transcript", sa.Boolean(), nullable=True))
    op.add_column("asks", sa.Column("materials", postgresql.ARRAY(sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("asks", "materials")
    op.drop_column("asks", "from_transcript")
