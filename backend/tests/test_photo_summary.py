"""Tests for the plain-language photo summary (issue 102)."""

from __future__ import annotations

import pytest

from app.ai.vision import summary
from app.schemas import ImageResult


def _img(prob: float, *signals: str) -> ImageResult:
    return ImageResult(
        url=f"https://example.com/{prob}.jpg", ai_probability=prob, signals=list(signals)
    )


def test_no_images_returns_none():
    assert summary.summarize([], "ro") is None
    assert summary.summarize([], "en") is None


def test_mock_summary_is_fixed_per_language():
    assert summary.mock_summary("ro") == summary.MOCK_PHOTO_SUMMARY["ro"]
    assert summary.mock_summary("en") == summary.MOCK_PHOTO_SUMMARY["en"]
    # Fixed, not derived from any image data.
    assert summary.mock_summary("ro").startswith("[MOCK]")


def test_all_real_photos_english():
    images = [
        _img(0.1, "Camera EXIF data present (Canon EOS 250D)"),
        _img(0.05, "No camera EXIF data"),
    ]
    text = summary.summarize(images, "en")
    assert text is not None
    assert "real photos" in text
    assert "AI" not in text


def test_all_real_photos_romanian():
    images = [_img(0.1), _img(0.2)]
    text = summary.summarize(images, "ro")
    assert text is not None
    assert "reale" in text


def test_all_ai_by_model_score():
    images = [_img(0.9, "Model score 0.90 (model)"), _img(0.85, "Model score 0.85 (model)")]
    text_en = summary.summarize(images, "en")
    assert "likely AI-generated" in text_en
    text_ro = summary.summarize(images, "ro")
    assert "generate de AI" in text_ro


def test_c2pa_ai_marker_is_reported_as_metadata_proof():
    images = [_img(0.2, "C2PA content credentials indicate AI generation"), _img(0.1)]
    text = summary.summarize(images, "en")
    assert "metadata" in text
    assert "AI-generated" in text


def test_exif_ai_tool_counts_as_metadata_proof():
    images = [_img(0.15, "EXIF Software names AI tool (Midjourney v6.1)")]
    text = summary.summarize(images, "en")
    assert "metadata" in text.lower()


def test_mixed_verdict_mentions_both():
    images = [_img(0.9, "Model score 0.90"), _img(0.1, "Camera EXIF data present (Canon)")]
    text = summary.summarize(images, "en")
    assert "likely AI-generated" in text
    assert "real photos" in text


def test_failed_images_are_reported_but_do_not_invent_a_verdict():
    images = [_img(0.1), _img(0.0, "Image download failed: timed out")]
    text = summary.summarize(images, "en")
    assert "real photo" in text
    assert "could not be checked" in text


def test_only_failures_says_so_without_a_verdict():
    images = [_img(0.0, "Image download failed: HTTP 404"), _img(0.0, "Invalid image data: broken")]
    text_en = summary.summarize(images, "en")
    assert "None of the 2 photos could be checked" in text_en
    assert "AI" not in text_en
    text_ro = summary.summarize(images, "ro")
    assert "nu a putut fi verificat" in text_ro


def test_summary_uses_only_existing_signals_no_invented_numbers():
    """The verdict counts must match the images given; no number appears out of nowhere."""
    images = [_img(0.9, "Model score 0.90"), _img(0.1), _img(0.1)]
    text = summary.summarize(images, "en")
    # one AI, two real, out of three scored
    assert "1 of the 3 photos look likely AI-generated" in text
    assert "2 look like real photos" in text


@pytest.mark.parametrize("language", ["ro", "en"])
def test_summary_is_at_most_three_sentences(language):
    images = [
        _img(0.9, "C2PA content credentials indicate AI generation"),
        _img(0.1),
        _img(0.0, "Image download failed: x"),
    ]
    text = summary.summarize(images, language)
    assert text is not None
    # Rough sentence count: no more than three sentences.
    assert text.count(".") <= 3


def test_listing_match_signals_feed_the_summary_english():
    images = [
        _img(0.1, "Camera EXIF data present (Canon)", "Photo does not match the listing title"),
        _img(0.1, "Looks like a stock or catalogue photo"),
    ]
    text = summary.summarize(images, "en")
    assert text is not None
    assert "does not seem to show the product in the title" in text
    assert "catalogue photo" in text


def test_listing_match_signals_feed_the_summary_romanian():
    images = [_img(0.1, "Photo does not match the listing title")]
    text = summary.summarize(images, "ro")
    assert text is not None
    assert "nu pare să arate produsul din titlu" in text


def test_summary_without_listing_match_signals_has_no_match_sentence():
    images = [_img(0.1), _img(0.2)]
    text = summary.summarize(images, "en")
    assert "Also," not in text
    assert "catalogue" not in text


def test_summary_stays_within_three_sentences_with_listing_match_and_failures():
    images = [
        _img(0.9, "C2PA content credentials indicate AI generation"),
        _img(0.1, "Photo does not match the listing title"),
        _img(0.1, "Looks like a stock or catalogue photo"),
        _img(0.0, "Image download failed: x"),
    ]
    text = summary.summarize(images, "en")
    assert text is not None
    assert text.count(".") <= 3


def test_reuse_signal_feeds_the_summary_english():
    from app.ai.vision.reuse import reuse_signal

    # Two of this listing's photos were found in other sellers' listings.
    images = [_img(0.1, reuse_signal(3)), _img(0.1, reuse_signal(1)), _img(0.1)]
    text = summary.summarize(images, "en")
    assert text is not None
    assert "2 photos also appear in other sellers' listings" in text


def test_reuse_signal_feeds_the_summary_romanian():
    from app.ai.vision.reuse import reuse_signal

    images = [_img(0.1, reuse_signal(1))]
    text = summary.summarize(images, "ro")
    assert text is not None
    assert "apare și în anunțuri ale altor vânzători" in text


def test_reuse_note_takes_priority_over_listing_match_within_three_sentences():
    from app.ai.vision.reuse import reuse_signal

    images = [
        _img(0.9, "C2PA content credentials indicate AI generation"),
        _img(0.1, reuse_signal(2)),
        _img(0.1, "Looks like a stock or catalogue photo"),
        _img(0.0, "Image download failed: x"),
    ]
    text = summary.summarize(images, "en")
    assert text is not None
    assert text.count(".") <= 3
    # The reuse note is kept; the lower-priority failure tail is dropped at the cap.
    assert "other sellers' listings" in text
