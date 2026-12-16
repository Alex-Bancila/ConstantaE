"""GDPR self-service endpoints: GET /me/export and DELETE /me (owner: Marius).

See docs/api-contract.md and docs/accounts.md (issue #84).
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentSession, current_session, get_store
from app.schemas import AccountExport, AnalysisResponse, ExportedSavedAnalysis, User
from app.services import sessions
from app.services.accounts import AccountStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/me", tags=["accounts"])

Store = Annotated[AccountStore, Depends(get_store)]
Current = Annotated[CurrentSession, Depends(current_session)]


@router.get("/export", response_model=AccountExport)
def export_account(current: Current, store: Store) -> AccountExport:
    """Exports all stored data for the signed-in user as JSON (no hashes)."""
    user = current.user
    records = store.list_all_saved_analyses(user.id)
    logger.info("Exported account data for user %s", user.id)
    return AccountExport(
        exported_at=sessions.now(),
        user=User(id=user.id, email=user.email, created_at=user.created_at),
        saved_analyses=[
            ExportedSavedAnalysis(
                id=record.id,
                analysis_id=record.analysis_id,
                url=record.url,
                title=record.title,
                site=record.site,
                saved_at=record.saved_at,
                result=AnalysisResponse.model_validate(record.result),
            )
            for record in records
        ],
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(current: Current, store: Store) -> Response:
    """Deletes the signed-in user, their sessions, and their saved analyses."""
    user_id = current.user.id
    store.delete_user(user_id)
    logger.info("Deleted user %s", user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
