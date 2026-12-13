"""Tests for AI-generated image detection and metadata checks."""

from __future__ import annotations

import io
import urllib.error
from types import SimpleNamespace

import pytest
from PIL import Image

from app.ai.vision import detector
from app.config import REPO_ROOT, get_settings

torch = pytest.importorskip("torch", reason="torch is not installed")


class _FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._stream = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self._stream.close()


def _make_jpeg_bytes(
    color: tuple[int, int, int] = (120, 180, 210),
    *,
    software: str | None = None,
    make: str | None = None,
    model: str | None = None,
    c2pa_payload: bytes | None = None,
) -> bytes:
    img = Image.new("RGB", (32, 32), color=color)
    exif = img.getexif()
    if software:
        exif[detector.EXIF_SOFTWARE] = software
    if make:
        exif[detector.EXIF_MAKE] = make
    if model:
        exif[detector.EXIF_MODEL] = model

    buf = io.BytesIO()
    if len(exif) > 0:
        img.save(buf, format="JPEG", quality=90, exif=exif)
    else:
        img.save(buf, format="JPEG", quality=90)

    data = buf.getvalue()
    if c2pa_payload:
        # Embed C2PA marker inside a JPEG comment segment (0xFFFE) before the EOI marker (0xFFD9).
        segment_len = (len(c2pa_payload) + 2).to_bytes(2, "big")
        comment_segment = b"\xff\xfe" + segment_len + c2pa_payload
        data = data[:-2] + comment_segment + data[-2:]
    return data


@pytest.fixture
def real_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AI_MODE", "real")
    get_settings.cache_clear()
    detector._load_detector.cache_clear()
    yield
    detector._load_detector.cache_clear()
    get_settings.cache_clear()


@pytest.fixture
def stub_low_model_score(monkeypatch: pytest.MonkeyPatch):
    """Stub the HF model to return a low AI probability (0.12) so metadata boosts are clear."""
    monkeypatch.setattr(detector, "_score_image", lambda image: 0.12)


def test_mock_mode_returns_stable_score():
    result = detector.detect("https://example.com/photo.jpg")
    assert 0.0 <= result.ai_probability <= 1.0
    assert result.signals == ["[MOCK] fake score"]


def test_real_mode_scores_small_images_and_loads_model_once(
    real_mode: None, monkeypatch: pytest.MonkeyPatch
):
    load_calls = 0

    class DummyProcessor:
        def __call__(self, images, return_tensors: str = "pt"):
            return SimpleNamespace(to=lambda device: {"pixel_values": torch.zeros((1, 3, 8, 8))})

    class DummyModel:
        config = SimpleNamespace(id2label={0: "artificial", 1: "real"})

        def to(self, device):
            return self

        def eval(self):
            return self

        def __call__(self, **inputs):
            # Logits [2.0, 0.0] -> softmax[0] ~= 0.88
            return SimpleNamespace(logits=torch.tensor([[2.0, 0.0]]))

    def fake_from_pretrained_processor(model_id: str):
        nonlocal load_calls
        load_calls += 1
        return DummyProcessor()

    monkeypatch.setattr(
        "transformers.AutoImageProcessor.from_pretrained", fake_from_pretrained_processor
    )
    monkeypatch.setattr(
        "transformers.AutoModelForImageClassification.from_pretrained",
        lambda model_id: DummyModel(),
    )

    samples = [
        REPO_ROOT / "qa" / "images" / "real" / "shoe_2.jpg",
        REPO_ROOT / "qa" / "images" / "real" / "shoe_3.jpg",
    ]
    payloads = {
        f"https://example.com/{path.name}": path.read_bytes() for path in samples if path.exists()
    }
    if not payloads:
        payloads = {
            "https://example.com/a.jpg": _make_jpeg_bytes((200, 50, 50)),
            "https://example.com/b.jpg": _make_jpeg_bytes((50, 200, 50)),
        }

    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(payloads[req.full_url]),
    )

    for url in payloads:
        result = detector.detect(url)
        assert result.url == url
        assert 0.0 <= result.ai_probability <= 1.0
        assert result.ai_probability == 0.88
        assert "No camera EXIF data" in result.signals
        assert any("Model score 0.88" in s for s in result.signals)

    # Model is loaded once across multiple detect() calls.
    assert load_calls == 1


def test_exif_software_naming_ai_tool_adds_signal_and_raises_probability(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    img_bytes = _make_jpeg_bytes(software="Midjourney v6.1")
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/mj.jpg")

    assert "EXIF Software names AI tool (Midjourney v6.1)" in result.signals
    assert "No camera EXIF data" in result.signals
    assert result.ai_probability >= detector.METADATA_AI_PROOF_MIN_PROBABILITY
    assert result.ai_probability > 0.12


def test_c2pa_credentials_add_signal_and_raise_probability(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    c2pa_bytes = b"urn:c2pa:1234-5678 c2pa.claim trainedAlgorithmicMedia"
    img_bytes = _make_jpeg_bytes(c2pa_payload=c2pa_bytes)
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/c2pa.jpg")

    assert "C2PA content credentials indicate AI generation" in result.signals
    assert result.ai_probability >= detector.METADATA_AI_PROOF_MIN_PROBABILITY
    assert result.ai_probability > 0.12


def test_real_photo_with_content_credentials_is_not_scored_as_ai(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    """A real phone photo can carry C2PA Content Credentials without any AI marker.

    Such credentials must not force the probability up to the AI-proof minimum; the
    model score (0.12 here) should stand.
    """
    # Genuine C2PA manifest with a real-camera capture action, no AI markers.
    c2pa_bytes = b"urn:c2pa:aaaa-bbbb c2pa.claim c2pa.actions c2pa.created digitalCapture"
    img_bytes = _make_jpeg_bytes(make="Apple", model="iPhone 15 Pro", c2pa_payload=c2pa_bytes)
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/phone-with-cr.jpg")

    assert "C2PA content credentials present" in result.signals
    assert "C2PA content credentials indicate AI generation" not in result.signals
    assert result.ai_probability == 0.12
    assert result.ai_probability < detector.METADATA_AI_PROOF_MIN_PROBABILITY


def test_ai_tool_names_match_as_whole_words(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    """"Imagenomic" (a real noise-reduction plugin) must not match the "imagen" keyword."""
    img_bytes = _make_jpeg_bytes(software="Imagenomic Portraiture 3")
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/imagenomic.jpg")

    assert not any("EXIF Software names AI tool" in s for s in result.signals)
    assert result.ai_probability == 0.12


def test_jumb_text_in_jpeg_comment_is_not_treated_as_c2pa(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    """The bytes "jumb" inside a JPEG comment (e.g. the word "jumbo") are not a JUMBF box."""
    img_bytes = _make_jpeg_bytes(c2pa_payload=b"jumbo shrimp photo, not a manifest")
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/jumbo.jpg")

    assert not any("C2PA" in s for s in result.signals)
    assert result.ai_probability == 0.12


def test_camera_exif_present_is_reported_in_plain_language(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    img_bytes = _make_jpeg_bytes(make="Canon", model="Canon EOS 250D", software="Adobe Lightroom")
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/camera.jpg")

    assert "Camera EXIF data present (Canon EOS 250D)" in result.signals
    assert "No camera EXIF data" not in result.signals
    assert not any("EXIF Software names AI tool" in s for s in result.signals)
    assert result.ai_probability == 0.12


def test_missing_camera_exif_adds_signal(
    real_mode: None, stub_low_model_score: None, monkeypatch: pytest.MonkeyPatch
):
    img_bytes = _make_jpeg_bytes()
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(img_bytes),
    )

    result = detector.detect("https://example.com/stripped.jpg")

    assert "No camera EXIF data" in result.signals
    assert result.ai_probability == 0.12


def test_download_timeout_returns_clear_signal(
    real_mode: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def raise_timeout(req, timeout=10):
        raise TimeoutError("timed out after 10s")

    monkeypatch.setattr(detector, "_open_url", raise_timeout)

    result = detector.detect("https://example.com/slow.jpg")
    assert result.ai_probability == 0.0
    # The reason is logged, not returned: it would tell the caller what the server can reach.
    assert result.signals == ["Image download failed"]
    assert "timed out" in caplog.text


def test_download_http_error_returns_clear_signal(
    real_mode: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def raise_404(req, timeout=10):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", hdrs=None, fp=None)

    monkeypatch.setattr(detector, "_open_url", raise_404)

    result = detector.detect("https://example.com/missing.jpg")
    assert result.ai_probability == 0.0
    assert result.signals == ["Image download failed"]
    assert "HTTP 404" in caplog.text


def test_download_size_limit_exceeded_via_header_returns_clear_signal(
    real_mode: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    too_big = str(detector.MAX_IMAGE_BYTES + 1)
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(b"tiny", headers={"Content-Length": too_big}),
    )

    result = detector.detect("https://example.com/huge.jpg")
    assert result.ai_probability == 0.0
    assert result.signals == ["Image download failed"]
    assert "exceeds size limit" in caplog.text


def test_download_size_limit_exceeded_via_stream_returns_clear_signal(
    real_mode: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setattr(detector, "MAX_IMAGE_BYTES", 1024)
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(b"x" * 2048),
    )

    result = detector.detect("https://example.com/stream-huge.jpg")
    assert result.ai_probability == 0.0
    assert result.signals == ["Image download failed"]
    assert "exceeds size limit" in caplog.text


def test_invalid_image_bytes_returns_clear_signal(real_mode: None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(b"not an image at all"),
    )

    result = detector.detect("https://example.com/corrupt.jpg")
    assert result.ai_probability == 0.0
    assert any("Invalid image data" in s for s in result.signals)


def test_real_haywoodsloan_model_on_small_images(real_mode: None, monkeypatch: pytest.MonkeyPatch):
    """End-to-end check with the actual haywoodsloan model on two small images."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    samples = {
        "https://example.com/real.jpg": _make_jpeg_bytes((40, 120, 200)),
        "https://example.com/shoe.jpg": (
            REPO_ROOT / "qa" / "images" / "real" / "shoe_3.jpg"
        ).read_bytes()
        if (REPO_ROOT / "qa" / "images" / "real" / "shoe_3.jpg").exists()
        else _make_jpeg_bytes((200, 100, 40)),
    }
    monkeypatch.setattr(
        detector,
        "_open_url",
        lambda req, timeout=10: _FakeResponse(samples[req.full_url]),
    )

    first = detector.detect("https://example.com/real.jpg")
    second = detector.detect("https://example.com/shoe.jpg")

    for res in (first, second):
        assert 0.0 <= res.ai_probability <= 1.0
        assert "No camera EXIF data" in res.signals
        assert any(detector.MODEL_ID in s and "Model score" in s for s in res.signals)

    assert detector._load_detector.cache_info().hits == 1
    assert detector._load_detector.cache_info().misses == 1
