"""Tests for the photo-reuse fingerprint (issue #104).

Both directions are checked on the repo's own photos in qa/: resized or recompressed
copies of a photo match it, and distinct photos never match each other.
"""

import io
import itertools

import numpy as np
import pytest
from PIL import Image

from app.ai.vision import reuse
from app.ai.vision.reuse import Fingerprint
from app.config import REPO_ROOT

# Distinct photos (no file appears twice under qa/images).
QA_PHOTOS = sorted(
    path
    for path in (REPO_ROOT / "qa" / "images").glob("*/*")
    if path.suffix in {".png", ".jpg", ".jpeg"}
)
SAMPLE_CARDS = [
    REPO_ROOT / "qa" / "pages" / "sample" / name for name in ("photo1.png", "photo2.png")
]


def _photo(seed: int, size: int = 300) -> Image.Image:
    """A deterministic, textured pseudo-photo so the hashes have real structure."""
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


def _copies(img: Image.Image) -> dict[str, bytes]:
    """Typical re-uploads of a photo: resized, recompressed, or both."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    return {
        "half size": _encode(rgb.resize((w // 2, h // 2))),
        "1.5x size": _encode(rgb.resize((w * 3 // 2, h * 3 // 2))),
        "JPEG q40": _encode(rgb, "JPEG", quality=40),
        "JPEG q75": _encode(rgb, "JPEG", quality=75),
        "half size + JPEG q50": _encode(rgb.resize((w // 2, h // 2)), "JPEG", quality=50),
        "160px thumbnail JPEG": _encode(
            rgb.resize((160, max(1, 160 * h // w))), "JPEG", quality=70
        ),
    }


def _fingerprint(data: bytes) -> Fingerprint:
    value = reuse.fingerprint(data)
    assert value is not None
    return value


def test_qa_photos_are_present():
    assert len(QA_PHOTOS) >= 20


def test_fingerprint_is_two_16_char_hex_hashes():
    value = _fingerprint(_encode(_photo(1)))
    for part in (value.dhash, value.phash):
        assert len(part) == 16
        int(part, 16)  # valid hex


def test_fingerprint_returns_none_for_non_image_bytes():
    assert reuse.fingerprint(b"this is not an image") is None


@pytest.mark.parametrize("colour", ["red", "blue", "white", (128, 128, 128)])
def test_flat_images_get_no_fingerprint(colour):
    # A flat image hashes to all zeros, so any two of them would "match".
    assert reuse.fingerprint(_encode(Image.new("RGB", (400, 400), colour))) is None


@pytest.mark.parametrize("path", SAMPLE_CARDS, ids=lambda p: p.name)
def test_plain_sample_cards_get_no_fingerprint(path):
    # qa/pages/sample/photo1.png and photo2.png are different images whose dHashes are
    # only 5 bits apart: too little structure to tell them apart, so neither is stored.
    assert reuse.fingerprint(path.read_bytes()) is None


@pytest.mark.parametrize("path", QA_PHOTOS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_resized_and_recompressed_copies_of_real_photos_match(path):
    original = _fingerprint(path.read_bytes())
    with Image.open(path) as img:
        copies = _copies(img)
    for name, data in copies.items():
        copy = _fingerprint(data)
        assert reuse.is_match(original, copy), (
            f"{name}: dHash {reuse.hamming_distance(original.dhash, copy.dhash)}, "
            f"pHash {reuse.hamming_distance(original.phash, copy.phash)}"
        )


def test_distinct_real_photos_never_match():
    fingerprints = {path.name: _fingerprint(path.read_bytes()) for path in QA_PHOTOS}
    for (name_a, a), (name_b, b) in itertools.combinations(fingerprints.items(), 2):
        assert not reuse.is_match(a, b), (
            f"{name_a} matched {name_b}: dHash {reuse.hamming_distance(a.dhash, b.dhash)}, "
            f"pHash {reuse.hamming_distance(a.phash, b.phash)}"
        )


@pytest.mark.parametrize("seed", [3, 4, 5])
def test_copies_of_synthetic_photos_match(seed):
    original = _photo(seed)
    expected = _fingerprint(_encode(original))
    for data in _copies(original).values():
        assert reuse.is_match(expected, _fingerprint(data))


def test_unrelated_synthetic_photos_do_not_match():
    a = _fingerprint(_encode(_photo(10)))
    for seed in range(11, 20):
        assert not reuse.is_match(a, _fingerprint(_encode(_photo(seed)))), f"seed {seed}"


def test_a_match_needs_both_hashes_to_agree():
    base = Fingerprint(dhash="0f0f0f0f0f0f0f0f", phash="00ff00ff00ff00ff")
    far = "f0f0f0f0f0f0f0f0"  # 64 bits from 0f0f...
    assert reuse.is_match(base, base)
    assert not reuse.is_match(base, Fingerprint(dhash=base.dhash, phash=far))
    assert not reuse.is_match(base, Fingerprint(dhash=far, phash=base.phash))


def test_hamming_distance_counts_differing_bits():
    assert reuse.hamming_distance("0000000000000000", "0000000000000000") == 0
    assert reuse.hamming_distance("0000000000000000", "0000000000000001") == 1
    assert reuse.hamming_distance("0000000000000000", "000000000000000f") == 4


def test_reuse_signal_wording():
    assert reuse.reuse_signal(1) == "This photo also appears in 1 other listing"
    assert reuse.reuse_signal(3) == "This photo also appears in 3 other listings"
    assert reuse.reuse_signal(3).startswith(reuse.REUSE_SIGNAL_PREFIX)


@pytest.mark.parametrize(
    ("url", "checked"),
    [
        ("https://www.olx.ro/d/oferta/bicicleta-IDabc.html", True),
        ("https://m.okazii.ro/x", True),
        ("https://www.vinted.ro/items/1-geaca", True),
        ("https://www.emag.ro/telefon/pd/D123/", False),
        ("https://altex.ro/telefon/cpd/X/", False),
        ("https://www.flanco.ro/telefon.html", False),
        ("https://shop.example/p?id=1", False),
        ("https://notolx.ro/x", False),
        ("", False),
        (None, False),
    ],
)
def test_reuse_is_checked_only_on_second_hand_marketplaces(url, checked):
    assert reuse.checks_reuse(url) is checked
