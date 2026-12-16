"""Create initial analyses and image_results tables.

Revision ID: 0001
Revises:
Create Date: 2026-12-12 21:05:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analyses",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("page_url", sa.Text(), nullable=True),
        sa.Column("page_title", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("trust_score", sa.Integer(), nullable=True),
        sa.Column("trust", postgresql.JSONB(), nullable=True),
        sa.Column("legal", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        if_not_exists=True,
    )
    op.create_table(
        "image_results",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("ai_probability", sa.Double(), nullable=False),
        sa.Column(
            "signals",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.ForeignKeyConstraint(["analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "ai_probability BETWEEN 0 AND 1", name="ck_image_results_ai_probability"
        ),
        sa.UniqueConstraint("analysis_id", "position", name="uq_image_results_analysis_position"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("image_results", if_exists=True)
    op.drop_table("analyses", if_exists=True)
