"""Estimates how likely an image is to be AI-generated (owner: Rareș).

Runs cheap metadata checks first (C2PA content credentials, an EXIF "Software" field
naming an AI tool, and camera EXIF data), then scores the image with the pretrained
Hugging Face detector (`haywoodsloan/ai-image-detector-deploy`) and combines the
findings into `signals` and `ai_probability`.
"""

from __future__ import annotations

import functools
import hashlib
import http.client
import io
import ipaddress
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from app.config import get_settings
from app.schemas import ImageResult

if TYPE_CHECKING:
    import torch
    from PIL import Image
    from transformers import ImageProcessingMixin, PreTrainedModel

MODEL_ID = "haywoodsloan/ai-image-detector-deploy"
# Part of the image cache key (app/workers/cache.py). Bump the number whenever the
# scoring changes, so results of the old detector are not served from the cache.
DETECTOR_VERSION = f"{MODEL_ID}@1"
DOWNLOAD_TIMEOUT_SECONDS = 10.0
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
CHUNK_SIZE = 64 * 1024
USER_AGENT = "OrderGuard/1.0"
# Shops serve images on the standard ports; anything else is refused (see _check_url).
ALLOWED_PORTS = frozenset({80, 443})
AI_LABELS = {"ai", "artificial", "fake", "generated", "ai-generated", "ai_generated", "sd"}

# First signal of a result that could not be scored. Callers use these to tell a
# failure apart from a real 0.0 score (e.g. so it is not cached).
DOWNLOAD_FAILED_SIGNAL = "Image download failed"
INVALID_IMAGE_SIGNAL = "Invalid image data"
FAILURE_SIGNALS: tuple[str, ...] = (DOWNLOAD_FAILED_SIGNAL, INVALID_IMAGE_SIGNAL)

# Minimum AI probability when metadata proves AI generation (C2PA AI marker or AI EXIF Software).
METADATA_AI_PROOF_MIN_PROBABILITY = 0.95

# EXIF tag IDs (TIFF / EXIF specification).
EXIF_MAKE = 0x010F
EXIF_MODEL = 0x0110
EXIF_SOFTWARE = 0x0131

# C2PA JUMBF box / XMP markers inside raw image bytes. These are matched as plain
# substrings, so each must be specific enough not to appear in ordinary image text
# (e.g. a JPEG comment). The JUMBF box type "jumb" is handled separately in
# _has_c2pa_credentials because the bare 4 bytes also occur in words like "jumbo".
C2PA_MARKERS: tuple[bytes, ...] = (
    b"urn:c2pa:",
    b"c2pa.claim",
    b"c2pa.assertions",
    b"c2pa.signature",
    b"dcterms:provenance",
)

# A real JUMBF superbox is a 4-byte big-endian length, the box type "jumb", and then a
# "jumd" description box. Requiring "jumb" to be immediately followed by "jumd" avoids
# matching the text "jumb" inside a JPEG comment or other ASCII payload.
JUMBF_SUPERBOX = re.compile(rb"jumb.{0,8}?jumd", re.DOTALL)

# C2PA digitalSourceType URIs and action strings that specifically indicate AI generation.
C2PA_AI_MARKERS: tuple[bytes, ...] = (
    b"trainedAlgorithmicMedia",
    b"compositeWithTrainedAlgorithmicMedia",
    b"algorithmicMedia",
    b"c2pa.ai_",
)

# Known AI image generators / tools that may appear in EXIF Software or XMP/PNG text chunks.
AI_SOFTWARE_KEYWORDS: tuple[str, ...] = (
    "midjourney",
    "dall-e",
    "dalle",
    "stable diffusion",
    "stablediffusion",
    "automatic1111",
    "comfyui",
    "invokeai",
    "firefly",
    "adobe firefly",
    "imagen",
    "flux",
    "leonardo",
    "ideogram",
    "recraft",
    "playground ai",
    "bing image creator",
    "novelai",
    "krea",
    "runway",
    "sora",
    "chatgpt",
    "openai",
    "gemini",
)


logger = logging.getLogger(__name__)


class DownloadError(Exception):
    """Raised when an image cannot be downloaded within the timeout or size limit."""


# The image URLs come from the page being analysed, so anyone can make the server fetch
# any address. Every request, including each redirect, is checked first: the host must
# resolve only to public addresses, on port 80 or 443. The connection then goes to the
# address that was checked, so a second DNS answer cannot swap in an internal one.
# ALLOW_PRIVATE_IMAGE_URLS turns the check off for local testing (qa/pages on localhost).


def _is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 zone such as %eth0
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.sixtofour is not None:
        return _is_public_address(str(ip.sixtofour))
    return True


def _check_url(url: str) -> str:
    """Returns the address to connect to for `url`, or raises DownloadError."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise DownloadError(f"Unsupported URL scheme: {parts.scheme or 'none'}")
    host = parts.hostname
    if not host:
        raise DownloadError("URL has no host")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise DownloadError("Invalid port") from exc
    allow_private = get_settings().allow_private_image_urls
    if not allow_private and port not in ALLOWED_PORTS:
        raise DownloadError(f"Port {port} is not allowed")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise DownloadError(f"Cannot resolve {host}: {exc}") from exc
    addresses = [str(info[4][0]) for info in infos]
    if not addresses:
        raise DownloadError(f"Cannot resolve {host}")
    if not allow_private:
        internal = [address for address in addresses if not _is_public_address(address)]
        if internal:
            raise DownloadError(f"{host} resolves to a non-public address ({internal[0]})")
    return addresses[0]


# Opens the socket; tests replace it to reach a local server.
_open_socket = socket.create_connection


def _connect_to(address: str, target: tuple[str, int], *args: Any) -> socket.socket:
    return _open_socket((address, target[1]), *args)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to the checked address; the Host header keeps the host name."""

    def __init__(self, address: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = functools.partial(_connect_to, address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects to the checked address; TLS still verifies the host name's certificate."""

    def __init__(self, address: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = functools.partial(_connect_to, address)


class _CheckedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        address = _check_url(req.full_url)
        return self.do_open(functools.partial(_PinnedHTTPConnection, address), req)


class _CheckedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        address = _check_url(req.full_url)
        return self.do_open(
            functools.partial(_PinnedHTTPSConnection, address), req, context=self._context
        )


def _build_opener() -> urllib.request.OpenerDirector:
    # Only what an image download needs. No proxy, which would look the host up itself,
    # and no ftp:, file: or data: handlers, so a redirect cannot lead to those either.
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.UnknownHandler(),
        _CheckedHTTPHandler(),
        _CheckedHTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


_OPENER = _build_opener()


def _open_url(request: urllib.request.Request, timeout: float) -> Any:
    """Opens an image URL through the checked opener. Tests replace this."""
    return _OPENER.open(request, timeout=timeout)


@dataclass
class MetadataFindings:
    signals: list[str] = field(default_factory=list)
    ai_proof: bool = False


def detect(image_url: str) -> ImageResult:
    if get_settings().ai_mode == "mock":
        return _mock_detect(image_url)
    return _real_detect(image_url)


def _mock_detect(image_url: str) -> ImageResult:
    # A stable fake score per URL, so the UI shows a mix of high and low values.
    probability = round(hashlib.sha256(image_url.encode()).digest()[0] / 255, 2)
    return ImageResult(url=image_url, ai_probability=probability, signals=["[MOCK] fake score"])


def _download_image(
    url: str,
    timeout: float | None = None,
    max_bytes: int | None = None,
) -> bytes:
    if timeout is None:
        timeout = DOWNLOAD_TIMEOUT_SECONDS
    if max_bytes is None:
        max_bytes = MAX_IMAGE_BYTES
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise DownloadError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _open_url(request, timeout) as response:
            content_length = response.headers.get("Content-Length")
            if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                raise DownloadError(
                    f"Image exceeds size limit ({int(content_length)} > {max_bytes} bytes)"
                )

            buffer = io.BytesIO()
            total = 0
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise DownloadError(f"Image exceeds size limit ({max_bytes} bytes)")
                buffer.write(chunk)
    except DownloadError:
        raise
    except urllib.error.HTTPError as exc:
        raise DownloadError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise DownloadError(str(reason)) from exc

    data = buffer.getvalue()
    if not data:
        raise DownloadError("Empty response body")
    return data


def _clean_exif_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="ignore")
    return str(value).replace("\x00", "").strip()


def _has_c2pa_credentials(raw_bytes: bytes) -> tuple[bool, bool]:
    """Return (has_c2pa_manifest, c2pa_indicates_ai)."""
    lower_bytes = raw_bytes.lower()
    has_c2pa = any(marker.lower() in lower_bytes for marker in C2PA_MARKERS) or bool(
        JUMBF_SUPERBOX.search(lower_bytes)
    )
    if not has_c2pa:
        return False, False
    # Only the C2PA AI markers prove AI generation. A keyword such as "openai" or
    # "firefly" could appear anywhere in the bytes (filename, comment, unrelated
    # metadata) and must not, on its own, turn a real photo's credentials into AI proof.
    indicates_ai = any(marker.lower() in lower_bytes for marker in C2PA_AI_MARKERS)
    return True, indicates_ai


def _match_ai_software(software: str) -> str | None:
    lowered = software.lower()
    for keyword in AI_SOFTWARE_KEYWORDS:
        # Match whole words only, so "imagen" does not match inside "Imagenomic".
        # \b is anchored to the alphanumeric edges of the keyword, which works for
        # multi-word and hyphenated names like "stable diffusion" and "dall-e".
        pattern = rf"\b{re.escape(keyword)}\b"
        if re.search(pattern, lowered):
            return keyword
    return None


def _inspect_metadata(raw_bytes: bytes, image: Image.Image) -> MetadataFindings:
    """Run cheap metadata checks: C2PA credentials, EXIF Software, and camera EXIF."""
    findings = MetadataFindings()

    # 1. C2PA Content Credentials check
    has_c2pa, c2pa_ai = _has_c2pa_credentials(raw_bytes)
    if has_c2pa:
        if c2pa_ai:
            findings.signals.append("C2PA content credentials indicate AI generation")
            # Content Credentials are proof of AI only when they carry an AI marker.
            # A real camera photo can also carry Content Credentials, so plain C2PA
            # presence must not force the AI probability up.
            findings.ai_proof = True
        else:
            findings.signals.append("C2PA content credentials present")

    # 2. EXIF Software & Camera Make/Model check
    exif = image.getexif()
    software = _clean_exif_text(exif.get(EXIF_SOFTWARE))
    if not software:
        # Also check PNG/WebP info dictionary if EXIF Software tag wasn't populated
        software = _clean_exif_text(image.info.get("Software") or image.info.get("software"))

    if software and _match_ai_software(software):
        findings.signals.append(f"EXIF Software names AI tool ({software})")
        findings.ai_proof = True

    make = _clean_exif_text(exif.get(EXIF_MAKE))
    model = _clean_exif_text(exif.get(EXIF_MODEL))
    if make or model:
        camera = (
            model
            if (make and model.lower().startswith(make.lower()))
            else f"{make} {model}".strip()
        )
        findings.signals.append(f"Camera EXIF data present ({camera})")
    else:
        findings.signals.append("No camera EXIF data")

    return findings


@lru_cache(maxsize=1)
def _load_detector(
    model_id: str = MODEL_ID,
) -> tuple[ImageProcessingMixin, PreTrainedModel, list[int], torch.device]:
    import torch
    from transformers import AutoImageProcessor, AutoModelForImageClassification

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    processor = AutoImageProcessor.from_pretrained(model_id)
    model = AutoModelForImageClassification.from_pretrained(model_id).to(device).eval()

    ai_indices = [
        int(idx)
        for idx, label in model.config.id2label.items()
        if label.strip().lower() in AI_LABELS
    ]
    if not ai_indices:
        raise RuntimeError(f"{model_id}: cannot map labels {model.config.id2label} to AI class")
    return processor, model, ai_indices, device


def _score_image(image: Image.Image) -> float:
    import torch

    processor, model, ai_indices, device = _load_detector()
    with torch.inference_mode():
        inputs = processor(images=image, return_tensors="pt").to(device)
        logits = model(**inputs).logits[0]
        probability = float(logits.softmax(-1)[ai_indices].sum())
    return max(0.0, min(1.0, probability))


def _real_detect(image_url: str) -> ImageResult:
    from PIL import Image, UnidentifiedImageError

    try:
        raw_bytes = _download_image(image_url)
    except DownloadError as exc:
        # The reason stays in the server log. Sent back, it would tell the caller what the
        # server can reach ("connection refused" against "not allowed" against a timeout).
        logger.warning("Image download failed for %r: %s", image_url, exc)
        return ImageResult(
            url=image_url,
            ai_probability=0.0,
            signals=[DOWNLOAD_FAILED_SIGNAL],
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            metadata = _inspect_metadata(raw_bytes, img)
            rgb_image = img.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        # Full decoder detail (PIL error text) stays in the server log. The signal is a
        # stable English marker; the user-facing wording comes from the localized photo
        # summary, which never echoes raw exception text.
        logger.warning("Invalid image data for %r: %s", image_url, exc)
        return ImageResult(
            url=image_url,
            ai_probability=0.0,
            signals=[INVALID_IMAGE_SIGNAL],
        )

    model_score = round(_score_image(rgb_image), 2)
    final_probability = (
        max(model_score, METADATA_AI_PROOF_MIN_PROBABILITY) if metadata.ai_proof else model_score
    )
    signals = [*metadata.signals, f"Model score {model_score:.2f} ({MODEL_ID})"]
    return ImageResult(
        url=image_url,
        ai_probability=final_probability,
        signals=signals,
    )
