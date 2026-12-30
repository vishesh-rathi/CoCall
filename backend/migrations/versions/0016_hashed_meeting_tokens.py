"""Meetings keep only a sha256 of their ingest and voice tokens (security review F11)

Existing tokens are hashed in place, so meetings in progress keep streaming. A downgrade can't
recover the tokens: it brings the columns back empty-handed (each holds the hash), and any
meeting still in progress then refuses its ingest and voice connections.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for token in ("ingest_token", "voice_token"):
        op.execute(
            f"UPDATE meetings SET {token} = encode(sha256(convert_to({token}, 'UTF8')), 'hex') "
            f"WHERE {token} IS NOT NULL"
        )
        op.alter_column("meetings", token, new_column_name=f"{token}_hash")


def downgrade() -> None:
    for token in ("ingest_token", "voice_token"):
        op.alter_column("meetings", f"{token}_hash", new_column_name=token)
