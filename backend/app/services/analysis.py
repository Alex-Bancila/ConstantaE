"""Runs the three checks for a page and keeps the result (owner: David).

With AI_MODE=real the image detector and the legal report depend on models, Postgres
and the Claude API, so each part runs on its own: if one fails, the error is logged
and that part is replaced by a fallback, while the other parts are still returned.
The images and the legal report run in parallel, and every run logs how long each
part took (see docs/real-mode-timing.md).

Prose follows page.language (issue #81): the trust messages, the photo summary and the
legal report. Image signals stay canonical English codes, which the extension translates
(see docs/api-contract.md), so the image cache is the same for every language. The
finished response is stored under its own analysis id, so it is always served in the
language of the request that made it.
"""

import logging
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse

from app import db, mock
from app.ai.rag import generate_report
from app.ai.vision import summary as photo_summary
from app.ai.vision.detector import FAILURE_SIGNALS
from app.config import get_settings
from app.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ImageResult,
    Language,
    LegalReport,
    PageData,
    TrustCheck,
    TrustReport,
)
from app.services.trust import run_trust_checks
from app.workers import cache, queue, store

logger = logging.getLogger(__name__)

# Signal of an image whose check crashed (as opposed to one the detector could not
# download or decode, which the detector reports itself).
IMAGE_FAILED_SIGNAL = "Image analysis failed"


@dataclass(frozen=True)
class StageTimings:
    """How long each part of one analysis took, in milliseconds."""

    trust_ms: float
    images_ms: float
    legal_ms: float
    total_ms: float

    def __str__(self) -> str:
        return (
            f"trust={self.trust_ms:.0f}ms images={self.images_ms:.0f}ms "
            f"legal={self.legal_ms:.0f}ms total={self.total_ms:.0f}ms"
        )


def start(page: PageData) -> AnalysisResponse:
    analysis_id = uuid.uuid4().hex
    meta = {
        "url": page.url,
        "title": page.title,
        "site": page.site or urlparse(page.url).hostname,
    }
    if get_settings().async_jobs:
        pending = AnalysisResponse(analysis_id=analysis_id, status=AnalysisStatus.PENDING)
        store.save_page(analysis_id, meta)
        store.save(pending)
        queue.enqueue(analysis_id, page)
        return pending

    result = run(analysis_id, page)
    store.save_page(analysis_id, meta)
    store.save(result)
    return result


def run(analysis_id: str, page: PageData) -> AnalysisResponse:
    result, _ = run_timed(analysis_id, page)
    return result


def run_timed(analysis_id: str, page: PageData) -> tuple[AnalysisResponse, StageTimings]:
    """Run the three checks and also return how long each one took."""
    started = time.perf_counter()

    trust, trust_ms = _timed(lambda: _safe_trust(page))
    failed_checks = [check for check in trust.checks if not check.passed] if trust else []

    # The images (download + model) and the legal report (search + LLM) don't depend
    # on each other, so the analysis takes as long as the slower of the two. The
    # images stay sequential within their thread: the vision model loads lazily and
    # CPU inference doesn't get faster by running several images at once.
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="analysis") as pool:
        images_future = pool.submit(_timed, lambda: [_safe_image(url) for url in page.images])
        legal_future = pool.submit(_timed, lambda: _safe_legal(page, failed_checks))
        images, images_ms = images_future.result()
        legal, legal_ms = legal_future.result()

    # Optional listing-photo check (issue #103, needs LLM_API_KEY) and photo-reuse check
    # (issue #104, needs DATABASE_URL). Both need the first few images' bytes, so they
    # are downloaded once and shared, and only when one of the checks can run. Real mode
    # only; failures are logged and never break the rest of the analysis.
    match_ms = 0.0
    reuse_ms = 0.0
    settings = get_settings()
    if settings.ai_mode == "real" and (settings.llm_api_key or settings.database_url):
        downloaded = _download_listing_images(page, images)
        if settings.llm_api_key:
            _, match_ms = _timed(lambda: _add_listing_match_signals(page, images, downloaded))
        if settings.database_url:
            _, reuse_ms = _timed(lambda: _check_photo_reuse(analysis_id, page, images, downloaded))

    timings = StageTimings(
        trust_ms=trust_ms,
        images_ms=images_ms,
        legal_ms=legal_ms,
        total_ms=_elapsed_ms(started),
    )
    logger.info(
        "analysis %s (%s, %d images): %s listing_match=%.0fms reuse=%.0fms",
        analysis_id,
        get_settings().ai_mode,
        len(page.images),
        timings,
        match_ms,
        reuse_ms,
    )
    result = AnalysisResponse(
        analysis_id=analysis_id,
        status=AnalysisStatus.DONE,
        images=images,
        trust=trust,
        legal=legal,
        photo_summary=_build_photo_summary(images, page.language),
    )
    db.record(result, page)
    return result, timings


def _build_photo_summary(images: list[ImageResult], language: Language) -> str | None:
    """A fixed sentence in mock mode; otherwise one derived from the image signals."""
    if not images:
        return None
    if get_settings().ai_mode == "mock":
        return photo_summary.mock_summary(language)
    return photo_summary.summarize(images, language)


def _download_listing_images(page: PageData, images: list[ImageResult]) -> list[tuple[str, bytes]]:
    """Download the first few scored photos once, shared by the #103 and #104 checks.

    Returns (url, bytes) for at most MAX_IMAGES images that downloaded cleanly; failed
    images are skipped. Any download error is logged, never raised.
    """
    from app.ai.vision import listing_match
    from app.ai.vision.detector import DownloadError, _download_image

    downloaded: list[tuple[str, bytes]] = []
    for image in images:
        if len(downloaded) >= listing_match.MAX_IMAGES:
            break
        if is_failed_image(image):
            continue
        try:
            downloaded.append((image.url, _download_image(image.url)))
        except DownloadError as exc:
            logger.info("Photo checks skipped %s: %s", image.url, exc)
    return downloaded


def _add_listing_match_signals(
    page: PageData, images: list[ImageResult], downloaded: list[tuple[str, bytes]]
) -> None:
    """Append "does not match the title" / "stock photo" signals in place (issue #103).

    Runs one vision call over the already-downloaded photo bytes and appends the
    resulting signals to the matching ImageResult. Any failure (including a Redis error
    from the verdict cache) is logged and leaves the images unchanged.
    """
    from app.ai.vision import listing_match
    from app.workers import listing_match_cache

    if not page.title or not page.title.strip() or not downloaded:
        return

    by_url = {image.url: image for image in images}
    try:
        verdicts = listing_match.check_photos(
            page.title,
            downloaded,
            cache_get=listing_match_cache.get,
            cache_set=listing_match_cache.set,
        )
    except Exception as error:  # noqa: BLE001 - the check must not break the analysis
        logger.warning("Listing-match check failed for %s: %s", page.url, error)
        return
    for url, verdict in verdicts.items():
        image = by_url.get(url)
        if image is None:
            continue
        for signal in verdict.signals():
            if signal not in image.signals:
                image.signals.append(signal)


def _check_photo_reuse(
    analysis_id: str,
    page: PageData,
    images: list[ImageResult],
    downloaded: list[tuple[str, bytes]],
) -> None:
    """Flag photos already seen in other sellers' listings, then remember this listing's.

    Issue #104. Appends "This photo also appears in N other listings" to the matching
    ImageResult, where N counts distinct listings (canonical URLs) by sellers other
    than this one, so analysing the same page again never inflates the count. Then
    appends this analysis's fingerprints under its server-side analysis_id; nothing a
    client submits can delete or replace rows stored by another submission. The URL
    and seller are client-reported, so the signal stays a hedged observation, never an
    accusation. Needs DATABASE_URL; any error is logged and leaves the images unchanged.
    """
    from app.ai.vision import reuse

    if not reuse.checks_reuse(page.url):  # retail shops share manufacturer photos
        return
    listing = db.listing_key(page.url)
    if not downloaded or listing is None:
        return

    by_url = {image.url: image for image in images}
    try:
        checked: list[tuple[ImageResult, reuse.Fingerprint]] = []
        for url, raw_bytes in downloaded:
            image = by_url.get(url)
            fingerprint = reuse.fingerprint(raw_bytes)
            if image is not None and fingerprint is not None:
                checked.append((image, fingerprint))
        if not checked:
            return

        fingerprints = [fingerprint for _, fingerprint in checked]
        seller = db.seller_hash(db.seller_identity(page))
        retention_days = get_settings().photo_reuse_retention_days
        connection = db.connect()
        try:
            counts = db.find_photo_reuse(connection, fingerprints, listing, seller, retention_days)
            db.save_photo_fingerprints(
                connection, analysis_id, fingerprints, listing, seller, retention_days
            )
        finally:
            connection.close()
    except Exception as error:  # noqa: BLE001 - reuse detection must not break the analysis
        logger.warning("Photo-reuse check failed for %s: %s", page.url, error)
        return

    for (image, _), others in zip(checked, counts, strict=True):
        if others > 0:
            signal = reuse.reuse_signal(others)
            if signal not in image.signals:
                image.signals.append(signal)


def is_failed_image(result: ImageResult) -> bool:
    """True if the image could not be scored, so its result must not be cached."""
    return any(
        signal.startswith(prefix)
        for signal in result.signals
        for prefix in (*FAILURE_SIGNALS, IMAGE_FAILED_SIGNAL)
    )


def _safe_trust(page: PageData) -> TrustReport | None:
    try:
        return run_trust_checks(page)
    except Exception:
        logger.exception("Trust checks failed for %s", page.url)
        return None


def _safe_image(url: str) -> ImageResult:
    try:
        return cache.detect_with_cache(url, should_cache=lambda result: not is_failed_image(result))
    except Exception as exc:
        # One broken image (or model) must not hide the other images and checks.
        # The details stay in the log; the user only sees that this image failed.
        logger.exception("Image analysis failed for %s", url)
        return ImageResult(
            url=url,
            ai_probability=0.0,
            signals=[f"{IMAGE_FAILED_SIGNAL}: {type(exc).__name__}"],
        )


def _safe_legal(page: PageData, failed_checks: list[TrustCheck]) -> LegalReport | None:
    try:
        # --- Language hook for the legal report (#81) ---
        # The language reaches the legal service as page.language: generate_report takes
        # the page, so no extra parameter is needed. The failed checks' messages that it
        # passes on to the LLM are already in that language. Still for the legal side
        # (#136-#138): the real summary on main is always Romanian; #137 makes
        # build_report follow page.language. The mock report's fixed texts are translated
        # here, so a Romanian demo popup has no English left.
        report = generate_report(page, failed_checks)
        if get_settings().ai_mode == "mock":
            report = mock.localize(report, page.language)
        return report
    except Exception:
        # e.g. Postgres down or the laws not ingested. The popup shows "no legal report".
        logger.exception("Legal report failed for %s", page.url)
        return None


def _timed[T](work: Callable[[], T]) -> tuple[T, float]:
    started = time.perf_counter()
    return work(), _elapsed_ms(started)


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def get(analysis_id: str) -> AnalysisResponse | None:
    result = store.load(analysis_id)
    if result is None:
        return None

    if result.status == AnalysisStatus.PENDING and get_settings().async_jobs:
        job = queue.get_job(analysis_id)
        if job and job.is_failed:
            failed = AnalysisResponse(analysis_id=analysis_id, status=AnalysisStatus.FAILED)
            store.save(failed)
            return failed

    return result


def get_page(analysis_id: str) -> dict[str, str | None] | None:
    return store.load_page(analysis_id)
