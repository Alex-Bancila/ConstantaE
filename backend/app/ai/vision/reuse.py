"""Spot photos reused across listings (owner: Rareș, issue #104).

Scam listings often reuse other sellers' photos. We keep a perceptual hash of every
analysed image in Postgres (never the image itself, see app.db) and, on each new
analysis, say when the same photo already showed up in listings by a different seller.

The perceptual hash is a 64-bit difference hash (dHash): the image is reduced to a tiny
9x8 grayscale grid and each pixel is compared with its right neighbour, giving one bit
per comparison. Because it works on a heavily downscaled grid, a resized or recompressed
copy of the same photo produces the same hash, or one only a few bits away. Two hashes
are treated as the same photo when their Hamming distance is at most MATCH_MAX_DISTANCE.

Real mode only; the store and the wiring live in app.db and app.services.analysis.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image

# dHash grid: HASH_SIZE rows, HASH_SIZE+1 columns, giving HASH_SIZE*HASH_SIZE = 64 bits.
HASH_SIZE = 8
HASH_BITS = HASH_SIZE * HASH_SIZE

# Two dHashes within this Hamming distance are the same photo. 0 is an exact grid match;
# this budget absorbs the bits that resizing or re-encoding (e.g. lower-quality JPEG) can
# flip, which stay in the single digits even for low-texture photos. It is far below the
# ~32-bit distance of unrelated photos, so distinct images never collide.
MATCH_MAX_DISTANCE = 10

# Signal appended to an ImageResult when its photo was already analysed in listings by
# other sellers. The photo summary (issue #102) matches this exact prefix.
REUSE_SIGNAL_PREFIX = "This photo also appears in"


def reuse_signal(other_listings: int) -> str:
    """Wording for a photo found in `other_listings` listings by different sellers."""
    noun = "other listing" if other_listings == 1 else "other listings"
    return f"{REUSE_SIGNAL_PREFIX} {other_listings} {noun}"


def phash(image_bytes: bytes) -> str | None:
    """Return the dHash of an image as a 16-char lowercase hex string, or None.

    None means the bytes could not be decoded; the caller then skips reuse tracking for
    that image rather than storing a bogus hash.
    """
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            return _dhash(img)
    except (UnidentifiedImageError, OSError, ValueError):
        return None


def _dhash(img: Image.Image) -> str:
    import numpy as np
    from PIL import Image as PILImage

    # Grayscale, then shrink to (HASH_SIZE+1) x HASH_SIZE. The extra column feeds the
    # horizontal "is each pixel brighter than its right neighbour?" comparison.
    small = img.convert("L").resize((HASH_SIZE + 1, HASH_SIZE), PILImage.Resampling.LANCZOS)
    pixels = np.asarray(small, dtype=np.int16)
    diff = pixels[:, 1:] > pixels[:, :-1]  # HASH_SIZE x HASH_SIZE boolean grid
    bits = diff.flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:0{HASH_BITS // 4}x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Number of differing bits between two hex dHash strings."""
    return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")


def is_match(hash_a: str, hash_b: str, max_distance: int = MATCH_MAX_DISTANCE) -> bool:
    """True if two dHashes are close enough to be the same photo."""
    return hamming_distance(hash_a, hash_b) <= max_distance
