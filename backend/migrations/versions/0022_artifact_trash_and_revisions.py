"""Artifacts in the Trash (ADR 0014), and what each Revision asked to change (ADR 0019)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("artifacts", sa.Column("deleted_by", sa.String(320), nullable=True))
    op.create_index("ix_artifacts_deleted_at", "artifacts", ["deleted_at"])
    op.add_column("artifact_versions", sa.Column("change", sa.Text(), nullable=True))
    # A purged Artifact leaves the same content-free record a meeting or Material does.
    op.drop_constraint("ck_purges_kind_known", "purges", type_="check")
    op.create_check_constraint(
        "ck_purges_kind_known", "purges", "kind IN ('meeting', 'material', 'artifact')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM purges WHERE kind = 'artifact'")
    op.drop_constraint("ck_purges_kind_known", "purges", type_="check")
    op.create_check_constraint("ck_purges_kind_known", "purges", "kind IN ('meeting', 'material')")
    op.drop_column("artifact_versions", "change")
    op.drop_index("ix_artifacts_deleted_at", table_name="artifacts")
    op.drop_column("artifacts", "deleted_by")
    op.drop_column("artifacts", "deleted_at")
