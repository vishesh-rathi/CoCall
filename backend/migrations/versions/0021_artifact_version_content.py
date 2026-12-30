"""Each Artifact Version's blocks and the passages it drew on (ADR 0019)

Kept with the Version so a Revision can start from them, and copied so purging a Material
leaves Versions already written as they are.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifact_versions", sa.Column("blocks", postgresql.JSONB(), nullable=True))
    op.add_column("artifact_versions", sa.Column("passages", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("artifact_versions", "passages")
    op.drop_column("artifact_versions", "blocks")
