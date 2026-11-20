"""Users, each Meeting's Owner, and its Recall ingest token

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    # Meetings from the pre-Panel tracer have no Owner, so nobody could ever be allowed to see them.
    op.execute("DELETE FROM meetings")
    op.add_column("meetings", sa.Column("owner_id", sa.Uuid(), nullable=False))
    op.add_column("meetings", sa.Column("ingest_token", sa.String(64), nullable=False))
    op.add_column(
        "meetings",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_meetings_owner_id_users", "meetings", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )
    op.create_unique_constraint("uq_meetings_ingest_token", "meetings", ["ingest_token"])
    op.create_index("ix_meetings_owner_id_created_at", "meetings", ["owner_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_meetings_owner_id_created_at", table_name="meetings")
    op.drop_constraint("uq_meetings_ingest_token", "meetings", type_="unique")
    op.drop_constraint("fk_meetings_owner_id_users", "meetings", type_="foreignkey")
    op.drop_column("meetings", "created_at")
    op.drop_column("meetings", "ingest_token")
    op.drop_column("meetings", "owner_id")
    op.drop_table("users")
