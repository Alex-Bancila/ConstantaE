"""Tests for the photo-reuse perceptual hash (issue #104)."""

import io

import numpy as np
import pytest
from PIL import Image

from app.ai.vision import reuse


def _photo(seed: int, size: int = 300) -> Image.Image:
    """A deterministic, textured pseudo-photo so dHash has real structure to hash."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size]
    arr = np.zeros((size, size))
    for _ in range(5):
        cx, cy, r, v = rng.integers([0, 0, 30, 60], [size, size, 90, 240])
        arr += v * np.exp(-(((x - cx) ** 2 + (y - cy) ** 2) / (2 * r * r)))
    arr = (arr + rng.integers(0, 25, (size, size))).clip(0, 255).astype("uint8")
    return Image.fromarray(arr).convert("RGB")


def _encode(img: Image.Image, fmt: str = "PNG", **kwargs: object) -> bytes:
    buffer = io.BytesIO()
    img.save(buffer, fmt, **kwargs)
    return buffer.getvalue()


def test_phash_is_16_hex_chars():
    value = reuse.phash(_encode(_photo(1)))
    assert value is not None
    assert len(value) == 16
    int(value, 16)  # valid hex


def test_phash_returns_none_for_non_image_bytes():
    assert reuse.phash(b"this is not an image") is None


def test_same_image_hashes_identically():
    data = _encode(_photo(2))
    assert reuse.phash(data) == reuse.phash(data)


@pytest.mark.parametrize("size", [(150, 160), (500, 480), (80, 300)])
def test_resized_copy_still_matches(size):
    original = _photo(3)
    h_original = reuse.phash(_encode(original))
    h_resized = reuse.phash(_encode(original.resize(size)))
    assert reuse.is_match(h_original, h_resized)


@pytest.mark.parametrize("quality", [40, 60, 75, 90])
def test_recompressed_jpeg_copy_still_matches(quality):
    original = _photo(4)
    h_original = reuse.phash(_encode(original))
    h_jpeg = reuse.phash(_encode(original, "JPEG", quality=quality))
    assert reuse.is_match(h_original, h_jpeg)


def test_resized_and_recompressed_copy_still_matches():
    original = _photo(5)
    h_original = reuse.phash(_encode(original))
    altered = reuse.phash(_encode(original.resize((170, 190)), "JPEG", quality=50))
    assert reuse.is_match(h_original, altered)


def test_unrelated_photos_do_not_match():
    h_a = reuse.phash(_encode(_photo(10)))
    for seed in range(11, 20):
        h_b = reuse.phash(_encode(_photo(seed)))
        assert not reuse.is_match(h_a, h_b), f"seed {seed} collided with seed 10"


def test_hamming_distance_counts_differing_bits():
    assert reuse.hamming_distance("0000000000000000", "0000000000000000") == 0
    assert reuse.hamming_distance("0000000000000000", "0000000000000001") == 1
    assert reuse.hamming_distance("0000000000000000", "000000000000000f") == 4


def test_reuse_signal_wording():
    assert reuse.reuse_signal(1) == "This photo also appears in 1 other listing"
    assert reuse.reuse_signal(3) == "This photo also appears in 3 other listings"
    assert reuse.reuse_signal(3).startswith(reuse.REUSE_SIGNAL_PREFIX)
