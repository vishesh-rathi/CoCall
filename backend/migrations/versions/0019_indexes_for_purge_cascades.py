"""Indexes on the foreign keys a meeting's purge cascades through

Deleting a meeting deletes its Utterances, and each Utterance deleted looks up the Verdicts on
it (`verdicts.utterance_id`); each Participant deleted looks up its Utterances
(`utterances.participant_id`). Without these indexes every lookup scans the whole table, across
all meetings.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_verdicts_utterance_id", "verdicts", ["utterance_id"])
    op.create_index("ix_utterances_participant_id", "utterances", ["participant_id"])


def downgrade() -> None:
    op.drop_index("ix_utterances_participant_id", "utterances")
    op.drop_index("ix_verdicts_utterance_id", "verdicts")
