import type { SavedPageDetail, SavedPagesPage } from './saved-pages';

/**
 * #79 currently specifies routes, but not list/detail JSON or pagination parameters.
 * These methods must map the agreed wire responses into our FRONTEND view models.
 * Tests supply an explicit mock adapter; production must not guess field aliases.
 *
 * David needs to confirm: list envelope and metadata/scores, cursor/offset parameters
 * and page size, the meaning of {id}, detail envelope, save/duplicate behaviour,
 * and whether POST { analysisId } is the final save payload. No response body is
 * assumed for save/delete. Global newest-first ordering is the backend's job.
 * Implement and enable this adapter after those examples are agreed in #79.
 */
export interface SavedPagesContract {
  listParams(cursor: string | null): Record<string, string>;
  decodeList(payload: unknown): SavedPagesPage;
  decodeDetail(payload: unknown): SavedPageDetail;
}

export const savedPagesContract: SavedPagesContract | null = null;
