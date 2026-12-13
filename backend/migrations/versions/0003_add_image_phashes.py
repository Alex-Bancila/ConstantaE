"""Add image_phashes for cross-listing photo reuse detection (issue #104).

Stores a perceptual hash (dHash) of every analysed image, never the image itself, so
we can tell when the same photo shows up in listings by different sellers.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "image_phashes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        # 64-bit dHash as a 16-char hex string (app.ai.vision.reuse.phash).
        sa.Column("phash", sa.Text(), nullable=False),
        # Identifies the seller of the listing, so reuse across the *same* seller
        # (re-analysing one page, a seller's own catalogue) is not flagged. Derived in
        # app.db.seller_key: CUI, else name, else the page host.
        sa.Column("seller_key", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        if_not_exists=True,
    )
    # Reuse lookup filters by seller_key (<> current) and scans the hashes; this index
    # keeps that scan off the full table and speeds the per-seller dedup on insert.
    op.create_index(
        "ix_image_phashes_seller_key",
        "image_phashes",
        ["seller_key"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_image_phashes_analysis_id",
        "image_phashes",
        ["analysis_id"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_image_phashes_analysis_id", table_name="image_phashes")
    op.drop_index("ix_image_phashes_seller_key", table_name="image_phashes")
    op.drop_table("image_phashes")
