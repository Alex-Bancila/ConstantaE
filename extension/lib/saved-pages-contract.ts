import type { SavedPageDetail, SavedPagesPage } from './saved-pages';

/** Saved analyses per request. The backend allows 1-50 (`SAVED_PAGE_MAX`). */
export const SAVED_PAGE_SIZE = 20;

/**
 * Maps the backend's saved-analyses responses (#79, backend/app/api/saved_analyses.py)
 * into the frontend view models. Examples: shared/example-saved-analysis-list.json and
 * shared/example-saved-analysis.json.
 *
 *   GET /me/analyses?limit=&cursor=  -> { items: [...], nextCursor: string | null }
 *   GET /me/analyses/{id}            -> { entry: {...}, analysis: AnalysisResponse }
 *
 * The wire format already uses the view-model field names, so decoding passes the payload
 * through; savedList/savedDetail then validate it and keep only the fields the UI uses
 * (for example, an entry's analysisId is dropped).
 */
export interface SavedPagesContract {
  listParams(cursor: string | null): Record<string, string>;
  decodeList(payload: unknown): SavedPagesPage;
  decodeDetail(payload: unknown): SavedPageDetail;
}

export const savedPagesContract: SavedPagesContract = {
  listParams: (cursor) => ({ limit: String(SAVED_PAGE_SIZE), ...(cursor ? { cursor } : {}) }),
  decodeList: (payload) => payload as SavedPagesPage,
  decodeDetail: (payload) => payload as SavedPageDetail,
};
