"""An Ask's answer drawn on a Material since purged is marked, so no follow-up shows it to the model

ADR 0014: a deleted Material stops shaping answers at once. Answers kept before this draw on no
purged Material as far as anyone knows.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "asks",
        sa.Column("drew_on_removed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("asks", "drew_on_removed")
