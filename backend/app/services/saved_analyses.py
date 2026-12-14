import base64
from datetime import UTC, datetime
from uuid import UUID

from app.schemas import AnalysisResponse, AnalysisStatus, SavedAnalysisScores
from app.services import analysis


class AnalysisNotFound(Exception):
    pass


class AnalysisNotFinished(Exception):
    pass


class InvalidCursor(Exception):
    pass


def scores_from(result: AnalysisResponse) -> SavedAnalysisScores:
    image_probability = max(
        (image.ai_probability for image in result.images),
        default=None,
    )
    seller_score = result.trust.score if result.trust is not None else None
    legal_sources = len(result.legal.citations) if result.legal is not None else None
    return SavedAnalysisScores(
        image_probability=image_probability,
        seller_score=seller_score,
        legal_sources=legal_sources,
    )


def encode_cursor(saved_at: datetime, saved_id: UUID) -> str:
    value = f"{saved_at.isoformat()}|{saved_id}"
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        saved_at_text, saved_id_text = value.rsplit("|", 1)
        if "|" in saved_at_text:
            raise ValueError
        saved_at = datetime.fromisoformat(saved_at_text.replace("Z", "+00:00"))
        if saved_at.tzinfo is None:
            raise ValueError
        saved_at = saved_at.astimezone(UTC)
        saved_id = UUID(saved_id_text)
    except Exception as error:
        raise InvalidCursor from error
    return saved_at, saved_id


def snapshot(analysis_id: str) -> tuple[AnalysisResponse, dict[str, str | None]]:
    result = analysis.get(analysis_id)
    if result is None:
        raise AnalysisNotFound
    if result.status != AnalysisStatus.DONE:
        raise AnalysisNotFinished
    meta = analysis.get_page(analysis_id)
    if meta is None:
        raise AnalysisNotFound
    return result, meta
