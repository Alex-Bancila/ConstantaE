"""Tests for the listing-photo match check (issue #103).

The vision call is stubbed, so these run free and deterministically. The real-API
accuracy run lives in app/ai/vision/evaluate_listing_match.py.
"""

from __future__ import annotations

import json

import pytest

from app.ai.vision import listing_match
from app.ai.vision.listing_match import PhotoVerdict
from app.config import REPO_ROOT

JPEG = b"\xff\xd8\xff\xe0tiny-jpeg-body"
PNG = b"\x89PNG\r\n\x1a\npng-body"
NOT_IMAGE = b"this is not an image"


def _verdicts_json(*pairs: tuple[bool, bool]) -> str:
    return json.dumps([{"matchesTitle": m, "isStockOrCatalogue": s} for m, s in pairs])


def test_cache_key_depends_on_both_image_and_title():
    a = listing_match.cache_key(JPEG, "Red shoe")
    same = listing_match.cache_key(JPEG, "red shoe")  # title normalised (case/space)
    other_title = listing_match.cache_key(JPEG, "Blue hat")
    other_image = listing_match.cache_key(PNG, "Red shoe")
    assert a == same
    assert a != other_title
    assert a != other_image


def test_parse_verdicts_reads_json_array():
    verdicts = listing_match.parse_verdicts(
        _verdicts_json((True, False), (False, True)), expected=2
    )
    assert verdicts == [PhotoVerdict(True, False), PhotoVerdict(False, True)]


def test_parse_verdicts_tolerates_code_fence():
    raw = "```json\n" + _verdicts_json((True, True)) + "\n```"
    assert listing_match.parse_verdicts(raw, expected=1) == [PhotoVerdict(True, True)]


def test_parse_verdicts_rejects_wrong_length():
    with pytest.raises(listing_match.ListingMatchError):
        listing_match.parse_verdicts(_verdicts_json((True, False)), expected=2)


def test_parse_verdicts_rejects_non_json():
    with pytest.raises(listing_match.ListingMatchError):
        listing_match.parse_verdicts("the photos look fine", expected=1)


def test_check_photos_one_call_for_several_images():
    calls = []

    def ask(system, title, blocks):
        calls.append((title, len(blocks)))
        return _verdicts_json((True, False), (False, False))

    verdicts = listing_match.check_photos(
        "Nice watch",
        [("https://x/1.jpg", JPEG), ("https://x/2.png", PNG)],
        ask_vision=ask,
    )
    assert len(calls) == 1
    assert calls[0] == ("Nice watch", 2)
    assert verdicts["https://x/1.jpg"] == PhotoVerdict(True, False)
    assert verdicts["https://x/2.png"] == PhotoVerdict(False, False)


def test_check_photos_caps_at_max_images():
    seen = []

    def ask(system, title, blocks):
        seen.append(len(blocks))
        return _verdicts_json(*[(True, False)] * len(blocks))

    images = [(f"https://x/{i}.jpg", JPEG) for i in range(listing_match.MAX_IMAGES + 2)]
    verdicts = listing_match.check_photos("Title", images, ask_vision=ask)
    assert seen == [listing_match.MAX_IMAGES]
    assert len(verdicts) == listing_match.MAX_IMAGES


def test_check_photos_skips_unsupported_media():
    def ask(system, title, blocks):
        return _verdicts_json((True, False))

    verdicts = listing_match.check_photos(
        "Title",
        [("https://x/a.bin", NOT_IMAGE), ("https://x/b.jpg", JPEG)],
        ask_vision=ask,
    )
    assert "https://x/a.bin" not in verdicts
    assert verdicts["https://x/b.jpg"] == PhotoVerdict(True, False)


def test_check_photos_uses_cache_and_only_sends_uncached():
    store: dict[str, PhotoVerdict] = {
        listing_match.cache_key(JPEG, "Title"): PhotoVerdict(True, True)
    }
    sent = []

    def ask(system, title, blocks):
        sent.append(len(blocks))
        return _verdicts_json((False, False))

    verdicts = listing_match.check_photos(
        "Title",
        [("https://x/cached.jpg", JPEG), ("https://x/fresh.png", PNG)],
        ask_vision=ask,
        cache_get=store.get,
        cache_set=lambda k, v: store.__setitem__(k, v),
    )
    # Only the uncached PNG is sent.
    assert sent == [1]
    assert verdicts["https://x/cached.jpg"] == PhotoVerdict(True, True)
    assert verdicts["https://x/fresh.png"] == PhotoVerdict(False, False)
    # The fresh verdict is now cached.
    assert listing_match.cache_key(PNG, "Title") in store


def test_check_photos_no_call_when_everything_cached():
    store = {listing_match.cache_key(JPEG, "Title"): PhotoVerdict(True, False)}

    def ask(system, title, blocks):
        raise AssertionError("should not call the model when all cached")

    verdicts = listing_match.check_photos(
        "Title", [("https://x/1.jpg", JPEG)], ask_vision=ask, cache_get=store.get
    )
    assert verdicts["https://x/1.jpg"] == PhotoVerdict(True, False)


def test_check_photos_swallows_call_failure():
    def ask(system, title, blocks):
        raise RuntimeError("API down")

    verdicts = listing_match.check_photos("Title", [("https://x/1.jpg", JPEG)], ask_vision=ask)
    assert verdicts == {}


def test_check_photos_returns_nothing_without_title():
    def ask(system, title, blocks):
        raise AssertionError("no title, no call")

    assert listing_match.check_photos("", [("https://x/1.jpg", JPEG)], ask_vision=ask) == {}
    assert listing_match.check_photos("   ", [("https://x/1.jpg", JPEG)], ask_vision=ask) == {}


def test_photo_verdict_signals():
    assert PhotoVerdict(True, False).signals() == []
    assert PhotoVerdict(False, False).signals() == [listing_match.MISMATCH_SIGNAL]
    assert PhotoVerdict(True, True).signals() == [listing_match.STOCK_SIGNAL]
    assert PhotoVerdict(False, True).signals() == [
        listing_match.MISMATCH_SIGNAL,
        listing_match.STOCK_SIGNAL,
    ]


def test_ten_labeled_cases_with_stubbed_model():
    """The 10 labeled listings score 10/10 when the model returns the expected answers.

    This exercises the full parse + verdict path on real local images with their
    expected answers; the real-API accuracy is measured by evaluate_listing_match.py.
    """
    cases = json.loads(
        (REPO_ROOT / "backend" / "tests" / "data" / "listing_match_cases.json").read_text("utf-8")
    )
    assert len(cases) == 10
    match_hits = 0
    stock_hits = 0
    for case in cases:
        image_path = REPO_ROOT / case["image"]
        assert image_path.exists(), f"missing test image {case['image']}"
        image_bytes = image_path.read_bytes()
        expected = case["expected"]

        def ask(system, title, blocks, _exp=expected):
            return _verdicts_json((_exp["matchesTitle"], _exp["isStockOrCatalogue"]))

        verdicts = listing_match.check_photos(
            case["title"], [(case["image"], image_bytes)], ask_vision=ask
        )
        verdict = verdicts[case["image"]]
        match_hits += verdict.matches_title == expected["matchesTitle"]
        stock_hits += verdict.is_stock_or_catalogue == expected["isStockOrCatalogue"]

    assert match_hits == 10
    assert stock_hits == 10
