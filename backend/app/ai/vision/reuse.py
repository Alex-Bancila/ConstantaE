"""Spot photos reused across listings (owner: Rareș, issue #104).

Scam listings often reuse other sellers' photos. We keep a perceptual fingerprint of
every analysed image in Postgres (never the image itself, see app.db) and, on each new
analysis, say when the same photo already showed up in other listings by a different
seller.

A fingerprint is two independent 64-bit perceptual hashes of the grayscale image:

- a difference hash (dHash): the image shrunk to a 9x8 grid, one bit per "is this
  cell brighter than its left neighbour?" comparison;
- a DCT hash (pHash): the image shrunk to 32x32, one bit per low-frequency DCT
  coefficient, set when it is above the median.

Both work on a heavily downscaled image, so a resized or recompressed copy of a photo
keeps (almost) the same bits. Two photos count as the same only when *both* hashes are
within their distance limit, which makes accidental matches between distinct photos
much rarer than with one hash.

Low-information images (a flat colour, a plain card with a few words on it) give
near-empty, unstable hashes: any two of them look alike. They get no fingerprint at
all, so they are never stored and never matched.

Real mode only; the store and the wiring live in app.db and app.services.analysis.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

HASH_BITS = 64
_DHASH_SIZE = 8  # 8 rows x 9 columns -> 64 comparisons
_PHASH_SIZE = 32  # image side for the DCT
_PHASH_LOW = 8  # keep the 8x8 lowest frequencies -> 64 bits

# Maximum Hamming distance for each hash to still count as the same photo. Resized and
# JPEG-recompressed copies of the repo's sample photos stay within 4 bits on either
# hash; distinct photos are 15+ bits apart on dHash and 24+ on pHash
# (tests/test_reuse.py checks both directions on the qa/ photos).
DHASH_MAX_DISTANCE = 8
PHASH_MAX_DISTANCE = 8

# Images whose 9x8 grayscale grid has a standard deviation below this (on 0-255) are
# too flat to fingerprint. The plain "Photo 1" / "Photo 2" cards in qa/pages/sample sit
# at about 5-6; the real photos in qa/ are all above 20.
MIN_GRID_STD = 12.0

# Second-hand marketplaces, where each listing should show the seller's own item, so a
# photo seen in another seller's listing is worth a warning. On retail shops (eMAG,
# Altex, Flanco) and unknown sites many sellers legitimately use the same manufacturer
# photos, so the check would warn on almost every product: it does not run there, and
# their photos are not stored.
REUSE_CHECK_HOSTS = ("olx.ro", "vinted.ro", "lajumate.ro", "okazii.ro", "publi24.ro")


def checks_reuse(url: str | None) -> bool:
    """True if photo reuse is checked (and remembered) for a listing at this URL."""
    from urllib.parse import urlparse

    if not url:
        return False
    host = (urlparse(url.strip()).hostname or "").lower()
    return any(host == domain or host.endswith(f".{domain}") for domain in REUSE_CHECK_HOSTS)


# Signal appended to an ImageResult when its photo was already analysed in listings by
# other sellers. The photo summary (issue #102) matches this exact prefix.
REUSE_SIGNAL_PREFIX = "This photo also appears in"


@dataclass(frozen=True)
class Fingerprint:
    """Two 64-bit perceptual hashes, each as a 16-char lowercase hex string."""

    dhash: str
    phash: str


def reuse_signal(other_listings: int) -> str:
    """Wording for a photo found in `other_listings` listings by different sellers."""
    noun = "other listing" if other_listings == 1 else "other listings"
    return f"{REUSE_SIGNAL_PREFIX} {other_listings} {noun}"


def fingerprint(image_bytes: bytes) -> Fingerprint | None:
    """Return the fingerprint of an image, or None.

    None means the bytes could not be decoded, or the image is too flat to fingerprint
    reliably; the caller then skips reuse tracking for that image.
    """
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            gray = img.convert("L")
    except (UnidentifiedImageError, OSError, ValueError):
        return None

    grid = _shrink(gray, _DHASH_SIZE + 1, _DHASH_SIZE)
    if float(grid.std()) < MIN_GRID_STD:
        return None
    return Fingerprint(dhash=_dhash(grid), phash=_phash(gray))


def is_match(a: Fingerprint, b: Fingerprint) -> bool:
    """True if two fingerprints are close enough on both hashes to be the same photo."""
    return (
        hamming_distance(a.dhash, b.dhash) <= DHASH_MAX_DISTANCE
        and hamming_distance(a.phash, b.phash) <= PHASH_MAX_DISTANCE
    )


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Number of differing bits between two hex hash strings."""
    return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")


def _shrink(gray: Image.Image, width: int, height: int) -> np.ndarray:
    import numpy as np
    from PIL import Image as PILImage

    small = gray.resize((width, height), PILImage.Resampling.LANCZOS)
    return np.asarray(small, dtype=np.float64)


def _dhash(grid: np.ndarray) -> str:
    # Each cell compared with its left neighbour: HASH_SIZE x HASH_SIZE booleans.
    return _to_hex(grid[:, 1:] > grid[:, :-1])


def _phash(gray: Image.Image) -> str:
    import numpy as np

    pixels = _shrink(gray, _PHASH_SIZE, _PHASH_SIZE)
    n = _PHASH_SIZE
    k = np.arange(n)
    # DCT-II basis; dct = C @ pixels @ C.T gives the 2-D transform.
    basis = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * n))
    dct = basis @ pixels @ basis.T
    low = dct[:_PHASH_LOW, :_PHASH_LOW].flatten()
    # The DC term (overall brightness) is left out of the median, as usual for pHash.
    return _to_hex(low > np.median(low[1:]))


def _to_hex(bits: np.ndarray) -> str:
    value = 0
    for bit in bits.flatten():
        value = (value << 1) | int(bit)
    return f"{value:0{HASH_BITS // 4}x}"
