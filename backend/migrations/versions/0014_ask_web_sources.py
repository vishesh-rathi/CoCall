"""Answers may rest on web pages looked up for them (ADR 0016), kept as `asks.web_sources`

Answers before this have none (null).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("asks", sa.Column("web_sources", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("asks", "web_sources")
