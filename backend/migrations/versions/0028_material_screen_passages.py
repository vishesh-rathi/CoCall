"""The sentences the injection screen flagged in a Material's documents (ADR 0016), so one planted
line leaves out only the passages holding it, not the whole page. Materials screened before this
keep their whole flagged pages.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "materials",
        sa.Column(
            "flagged_passages",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("materials", "flagged_passages")
