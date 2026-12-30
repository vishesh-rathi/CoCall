"""The injection screen's outcome on each Material (ADR 0016): whether its text was screened for
instructions aimed at CoCall, and which of its documents were flagged. Existing Materials start
unscreened, so the screen catches up on them, and they stay out of meeting answers until it has.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "materials",
        sa.Column("screened", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "materials",
        sa.Column(
            "flagged",
            postgresql.ARRAY(sa.Integer()),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("materials", "flagged")
    op.drop_column("materials", "screened")
