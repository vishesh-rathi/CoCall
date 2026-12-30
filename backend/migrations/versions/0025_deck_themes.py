"""Deck Themes (ADR 0022): the Themes people upload, and the one each Deck is laid out in

`deck_themes` keeps each uploaded Theme for whoever uploaded it: the template emptied of slides,
its colours and fonts as the Panel shows them, and the picture of its first slide it was saved
with. Removing one from the list only marks it, so Decks laid out in it can still be revised.

A Deck names its Theme by a Preset's key or an uploaded Theme's id, never both, with the
uploaded Theme's name as it was. Every other Artifact, and every Deck requested before, names
none: a Deck is then laid out in the default Preset.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deck_themes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("template", sa.LargeBinary(), nullable=False),
        sa.Column("look", postgresql.JSONB(), nullable=False),
        sa.Column("thumbnail", sa.LargeBinary(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_deck_themes"),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="fk_deck_themes_owner_id_users", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_deck_themes_owner_id", "deck_themes", ["owner_id", "created_at"])
    op.add_column("artifacts", sa.Column("theme_preset", sa.Text(), nullable=True))
    op.add_column("artifacts", sa.Column("theme_id", sa.Uuid(), nullable=True))
    op.add_column("artifacts", sa.Column("theme_name", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_artifacts_theme_id_deck_themes",
        "artifacts",
        "deck_themes",
        ["theme_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_artifacts_one_theme", "artifacts", "theme_preset IS NULL OR theme_id IS NULL"
    )


def downgrade() -> None:
    op.drop_constraint("ck_artifacts_one_theme", "artifacts", type_="check")
    op.drop_constraint("fk_artifacts_theme_id_deck_themes", "artifacts", type_="foreignkey")
    op.drop_column("artifacts", "theme_name")
    op.drop_column("artifacts", "theme_id")
    op.drop_column("artifacts", "theme_preset")
    op.drop_index("ix_deck_themes_owner_id", table_name="deck_themes")
    op.drop_table("deck_themes")
