"""Add image_phashes for cross-listing photo reuse detection (issue #104).

Stores two perceptual hashes of each analysed photo, never the image itself, keyed by
the listing's canonical URL, so we can tell when the same photo shows up in listings by
different sellers. The seller is stored only as a keyed hash. Rows expire after
PHOTO_REUSE_RETENTION_DAYS (see docs/photo-reuse.md).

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
        # Canonical listing URL: scheme, host and path, no query (app.db.listing_key).
        # Reuse is counted per listing, and a re-analysis replaces the listing's rows.
        sa.Column("listing_url", sa.Text(), nullable=False),
        # HMAC-SHA256 of the seller's CUI, name or page host (app.db.seller_hash), so
        # photos a seller reuses in their own listings are not flagged. Never the name.
        sa.Column("seller_hash", sa.Text(), nullable=False),
        # Two 64-bit perceptual hashes as 16-char hex (app.ai.vision.reuse.fingerprint).
        sa.Column("dhash", sa.Text(), nullable=False),
        sa.Column("phash", sa.Text(), nullable=False),
        sa.Column(
            "seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        if_not_exists=True,
    )
    # A re-analysis replaces the rows of its listing.
    op.create_index(
        "ix_image_phashes_listing_url",
        "image_phashes",
        ["listing_url"],
        if_not_exists=True,
    )
    # Retention: rows older than PHOTO_REUSE_RETENTION_DAYS are deleted and not matched.
    op.create_index(
        "ix_image_phashes_seen_at",
        "image_phashes",
        ["seen_at"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_image_phashes_seen_at", table_name="image_phashes")
    op.drop_index("ix_image_phashes_listing_url", table_name="image_phashes")
    op.drop_table("image_phashes")
