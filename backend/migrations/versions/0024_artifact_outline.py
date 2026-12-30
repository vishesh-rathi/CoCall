"""A Deck's Outline, as the requester uploaded it: its file's name and text (ADR 0021)

Both empty for every other Artifact, and for a Deck without one.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("outline_filename", sa.Text(), nullable=True))
    op.add_column("artifacts", sa.Column("outline_text", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_artifacts_outline_whole",
        "artifacts",
        "(outline_filename IS NULL) = (outline_text IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_artifacts_outline_whole", "artifacts", type_="check")
    op.drop_column("artifacts", "outline_text")
    op.drop_column("artifacts", "outline_filename")
