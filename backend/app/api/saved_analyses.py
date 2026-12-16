from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import CurrentSession, current_session, get_store
from app.schemas import (
    SAVED_PAGE_DEFAULT,
    SAVED_PAGE_MAX,
    AnalysisResponse,
    SaveAnalysisRequest,
    SavedAnalysis,
    SavedAnalysisList,
    SavedAnalysisSummary,
)
from app.services.accounts import AccountStore, SavedAnalysisRecord
from app.services.saved_analyses import (
    AnalysisNotFinished,
    AnalysisNotFound,
    InvalidCursor,
    decode_cursor,
    encode_cursor,
    scores_from,
    snapshot,
)

router = APIRouter(prefix="/me/analyses", tags=["saved-analyses"])

NOT_FOUND = "Saved analysis not found"


def _parse_saved_id(value: str) -> UUID:
    try:
        return UUID(value)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


def _summary(record: SavedAnalysisRecord) -> SavedAnalysisSummary:
    result = AnalysisResponse.model_validate(record.result)
    return SavedAnalysisSummary(
        id=record.id,
        analysis_id=record.analysis_id,
        url=record.url,
        title=record.title,
        site=record.site,
        saved_at=record.saved_at,
        scores=scores_from(result),
    )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=SavedAnalysisSummary)
def save_analysis(
    body: SaveAnalysisRequest,
    http_response: Response,
    current: Annotated[CurrentSession, Depends(current_session)],
    store: Annotated[AccountStore, Depends(get_store)],
) -> SavedAnalysisSummary:
    try:
        result, meta = snapshot(body.analysis_id)
    except AnalysisNotFound:
        raise HTTPException(status_code=404, detail="Analysis not found") from None
    except AnalysisNotFinished:
        raise HTTPException(status_code=409, detail="Analysis is not finished") from None

    record, created = store.save_analysis(
        user_id=current.user.id,
        analysis_id=body.analysis_id,
        url=meta["url"] or "",
        title=meta.get("title"),
        site=meta.get("site"),
        result=result,
        saved_at=datetime.now(UTC),
    )
    response = _summary(record)
    if not created:
        http_response.status_code = status.HTTP_200_OK
    return response


@router.get("", response_model=SavedAnalysisList)
def list_saved_analyses(
    current: Annotated[CurrentSession, Depends(current_session)],
    store: Annotated[AccountStore, Depends(get_store)],
    limit: int = Query(default=SAVED_PAGE_DEFAULT, ge=1, le=SAVED_PAGE_MAX),
    cursor: str | None = None,
) -> SavedAnalysisList:
    after = None
    if cursor is not None:
        try:
            after = decode_cursor(cursor)
        except InvalidCursor:
            raise HTTPException(status_code=422, detail="Invalid cursor") from None

    records = store.list_saved_analyses(current.user.id, limit=limit + 1, after=after)
    has_next = len(records) > limit
    page = records[:limit]
    next_cursor = None
    if has_next:
        last = page[-1]
        next_cursor = encode_cursor(last.saved_at, last.id)
    return SavedAnalysisList(
        items=[_summary(record) for record in page],
        next_cursor=next_cursor,
    )


@router.get("/{saved_id}", response_model=SavedAnalysis)
def get_saved_analysis(
    saved_id: str,
    current: Annotated[CurrentSession, Depends(current_session)],
    store: Annotated[AccountStore, Depends(get_store)],
) -> SavedAnalysis:
    parsed_id = _parse_saved_id(saved_id)
    record = store.get_saved_analysis(current.user.id, parsed_id)
    if record is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return SavedAnalysis(
        entry=_summary(record),
        analysis=AnalysisResponse.model_validate(record.result),
    )


@router.delete("/{saved_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_analysis(
    saved_id: str,
    current: Annotated[CurrentSession, Depends(current_session)],
    store: Annotated[AccountStore, Depends(get_store)],
) -> Response:
    parsed_id = _parse_saved_id(saved_id)
    if not store.delete_saved_analysis(current.user.id, parsed_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
