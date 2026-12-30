"""Artifacts and their Versions (ADR 0019)

An Artifact is shared by the Owner and every Delegate of its meeting, so it outlives the account
of whoever requested it: their name stays, the reference goes.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=True),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("request", sa.Text(), nullable=False),
        sa.Column("length", sa.Text(), nullable=False),
        sa.Column("sources", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_artifacts"),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name="fk_artifacts_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["users.id"],
            name="fk_artifacts_requested_by_id_users",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_artifacts_meeting_id", "artifacts", ["meeting_id", "created_at"])
    op.create_index("ix_artifacts_requested_by_id", "artifacts", ["requested_by_id"])
    op.create_table(
        "artifact_versions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("failure", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("unsupported_figures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_artifact_versions"),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["artifacts.id"],
            name="fk_artifact_versions_artifact_id_artifacts",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "artifact_id", "number", name="uq_artifact_versions_artifact_id_number"
        ),
    )
    op.create_index("ix_artifact_versions_status", "artifact_versions", ["status"])


def downgrade() -> None:
    op.drop_index("ix_artifact_versions_status", "artifact_versions")
    op.drop_table("artifact_versions")
    op.drop_index("ix_artifacts_requested_by_id", "artifacts")
    op.drop_index("ix_artifacts_meeting_id", "artifacts")
    op.drop_table("artifacts")
