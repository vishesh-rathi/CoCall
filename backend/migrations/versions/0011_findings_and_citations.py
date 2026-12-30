"""Verdicts keep each Source's Finding with its Citation, may await the post-call pass or a
Material still Indexing, and may be Conflicting Sources; Ask answers keep their Citations

Existing Verdicts' Material and quote become a Materials Finding.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "verdicts",
        sa.Column("findings", postgresql.JSONB(), nullable=False, server_default="[]"),
    )
    op.execute(
        """
        UPDATE verdicts SET findings = jsonb_build_array(jsonb_build_object(
            'source', 'materials', 'outcome', outcome, 'correction', correction,
            'citation', CASE WHEN source IS NULL THEN NULL ELSE jsonb_build_object(
                'material_id', NULL, 'filename', source, 'location', '',
                'passage', quote, 'quote', quote) END))
        """
    )
    op.drop_column("verdicts", "source")
    op.drop_column("verdicts", "quote")
    for column, default in (
        ("web_eligible", sa.false()),
        ("specific", sa.true()),
        ("awaiting_indexing", sa.false()),
    ):
        op.add_column(
            "verdicts", sa.Column(column, sa.Boolean(), nullable=False, server_default=default)
        )
    op.alter_column("verdicts", "outcome", nullable=True)
    op.drop_constraint("ck_verdicts_outcome_known", "verdicts")
    op.create_check_constraint(
        "outcome_known",
        "verdicts",
        "outcome IS NULL"
        " OR outcome IN ('supported', 'contradicted', 'unverifiable', 'conflicting')",
    )
    op.create_index(
        "ix_verdicts_awaiting",
        "verdicts",
        ["meeting_id"],
        postgresql_where=sa.text("outcome IS NULL OR awaiting_indexing"),
    )
    op.add_column("asks", sa.Column("citations", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("asks", "citations")
    op.drop_index("ix_verdicts_awaiting", "verdicts")
    op.execute("DELETE FROM verdicts WHERE outcome IS NULL OR outcome = 'conflicting'")
    # Named as upgrade() created it: migrations don't apply the naming convention.
    op.drop_constraint("outcome_known", "verdicts")
    op.create_check_constraint(
        "ck_verdicts_outcome_known",
        "verdicts",
        "outcome IN ('supported', 'contradicted', 'unverifiable')",
    )
    op.alter_column("verdicts", "outcome", nullable=False)
    for column in ("awaiting_indexing", "specific", "web_eligible"):
        op.drop_column("verdicts", column)
    op.add_column("verdicts", sa.Column("quote", sa.Text(), nullable=True))
    op.add_column("verdicts", sa.Column("source", sa.String(255), nullable=True))
    op.execute(
        "UPDATE verdicts SET source = findings->0->'citation'->>'filename',"
        " quote = findings->0->'citation'->>'quote'"
    )
    op.drop_column("verdicts", "findings")
