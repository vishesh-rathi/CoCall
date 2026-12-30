"""Accounts are known by their Clerk user, so a changed email keeps its meetings.

Accounts from before take their Clerk user on the next sign-in, by email.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("clerk_user_id", sa.String(255), nullable=True))
    op.create_unique_constraint("uq_users_clerk_user_id", "users", ["clerk_user_id"])
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=True)


def downgrade() -> None:
    # An account whose email passed to someone else keeps its meetings under a name nobody has.
    op.execute("UPDATE users SET email = id::text || '@no-email.invalid' WHERE email IS NULL")
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=False)
    op.drop_constraint("uq_users_clerk_user_id", "users", type_="unique")
    op.drop_column("users", "clerk_user_id")
