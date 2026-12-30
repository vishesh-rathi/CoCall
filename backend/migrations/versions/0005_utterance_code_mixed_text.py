"""Utterances keep their code-mixed text alongside the native-script text

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("utterances", sa.Column("code_mixed_text", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("utterances", "code_mixed_text")
