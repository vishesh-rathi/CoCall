"""Materials live in the Knowledge Base (Indexing state, document locations, no stored text);
meetings and Materials go to the Trash before a purge, which leaves an audit record; per-meeting
web checks

Materials uploaded before the Knowledge Base were never ingested, so they read as failed.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BEFORE_KNOWLEDGE_BASE = "Uploaded before the Knowledge Base; upload it again"


def upgrade() -> None:
    op.drop_column("materials", "text")
    op.add_column(
        "materials",
        sa.Column("state", sa.String(16), nullable=False, server_default="failed"),
    )
    op.alter_column("materials", "state", server_default=None)
    op.create_check_constraint(
        "state_known", "materials", "state IN ('indexing', 'ready', 'failed')"
    )
    op.add_column("materials", sa.Column("failure", sa.Text(), nullable=True))
    op.execute(f"UPDATE materials SET failure = '{_BEFORE_KNOWLEDGE_BASE}'")
    op.add_column(
        "materials",
        sa.Column("searchable", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "materials",
        sa.Column("locations", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )
    for table in ("materials", "meetings"):
        op.add_column(table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(table, sa.Column("deleted_by", sa.String(320), nullable=True))
        op.create_index(f"ix_{table}_deleted_at", table, ["deleted_at"])
    op.add_column(
        "meetings",
        sa.Column("web_checks", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "purges",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("deleted_by", sa.String(320), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "purged_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_purges"),
        sa.CheckConstraint("kind IN ('meeting', 'material')", name="ck_purges_kind_known"),
    )


def downgrade() -> None:
    op.drop_table("purges")
    op.drop_column("meetings", "web_checks")
    for table in ("materials", "meetings"):
        op.drop_index(f"ix_{table}_deleted_at", table)
        op.drop_column(table, "deleted_by")
        op.drop_column(table, "deleted_at")
    op.drop_column("materials", "locations")
    op.drop_column("materials", "searchable")
    op.drop_column("materials", "failure")
    # Named as upgrade() created it: migrations don't apply the naming convention.
    op.drop_constraint("state_known", "materials")
    op.drop_column("materials", "state")
    op.add_column("materials", sa.Column("text", sa.Text(), nullable=False, server_default=""))
