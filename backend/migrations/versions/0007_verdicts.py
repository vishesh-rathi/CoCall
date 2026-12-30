"""The Verifier's Verdicts on each Claim, with the Material passage they rest on

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "verdicts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("utterance_id", sa.BigInteger(), nullable=False),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        # The Material's name, kept as cited even if the Material is deleted later.
        sa.Column("source", sa.String(255), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("correction", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_verdicts"),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name="fk_verdicts_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["utterance_id"],
            ["utterances.id"],
            name="fk_verdicts_utterance_id_utterances",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "outcome IN ('supported', 'contradicted', 'unverifiable')",
            name="ck_verdicts_outcome_known",
        ),
        sa.CheckConstraint(
            "correction IS NULL OR outcome = 'contradicted'",
            name="ck_verdicts_correction_only_if_contradicted",
        ),
    )
    op.create_index("ix_verdicts_meeting_id", "verdicts", ["meeting_id"])


def downgrade() -> None:
    op.drop_table("verdicts")
