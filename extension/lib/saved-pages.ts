import { legalReportAdapter } from './legal-contract';
import { normalizeLegalView } from './legal-view';
import { AuthError } from './messages';
import type { AnalysisResponse, LegalReport } from './types';

// Frontend view models; saved-pages-contract.ts maps the backend responses into them.
export interface SavedPageSummary {
  id: string;
  title: string | null;
  site: string | null;
  url: string;
  savedAt: string;
  scores: { imageProbability: number | null; sellerScore: number | null; legalSources: number | null };
}

export interface SavedPagesPage {
  items: SavedPageSummary[];
  // An opaque continuation value; the adapter translates backend pagination.
  nextCursor: string | null;
}

export interface SavedPageDetail {
  entry: SavedPageSummary;
  analysis: AnalysisResponse;
}

export function validSavedId(value: unknown): value is string {
  return typeof value === 'string' && Boolean(value.trim()) && value.length <= 128
    && value !== '.' && value !== '..' && !/[\x00-\x1f\x7f]/.test(value);
}

function invalid(): never { throw new AuthError('savedInvalidResponse'); }
function nullableText(value: unknown): value is string | null { return value === null || typeof value === 'string'; }
function score(value: unknown, maximum: number): value is number | null {
  return value === null || (typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= maximum);
}

// Validate and project adapter output before it crosses the background boundary.
export function savedSummary(value: SavedPageSummary): SavedPageSummary {
  if (!value || !validSavedId(value.id) || !nullableText(value.title) || !nullableText(value.site)
    || typeof value.url !== 'string' || typeof value.savedAt !== 'string' || !Number.isFinite(Date.parse(value.savedAt))
    || !value.scores || !score(value.scores.imageProbability, 1) || !score(value.scores.sellerScore, 100)
    || !(value.scores.legalSources === null || (Number.isSafeInteger(value.scores.legalSources) && value.scores.legalSources >= 0))) invalid();
  return { id: value.id, title: value.title, site: value.site, url: value.url, savedAt: value.savedAt,
    scores: { imageProbability: value.scores.imageProbability, sellerScore: value.scores.sellerScore, legalSources: value.scores.legalSources } };
}

export function savedList(value: SavedPagesPage): SavedPagesPage {
  if (!value || !Array.isArray(value.items) || !(value.nextCursor === null
    || (typeof value.nextCursor === 'string' && Boolean(value.nextCursor) && value.nextCursor.length <= 2048))) invalid();
  const items = value.items.map(savedSummary);
  if (new Set(items.map((entry) => entry.id)).size !== items.length) invalid();
  return { items: items.sort((a, b) => Date.parse(b.savedAt) - Date.parse(a.savedAt)), nextCursor: value.nextCursor };
}

export function savedDetail(value: SavedPageDetail): SavedPageDetail {
  if (!value) invalid();
  const entry = savedSummary(value.entry);
  const analysis = value.analysis;
  if (!analysis || !validSavedId(analysis.analysisId) || analysis.status !== 'done' || !Array.isArray(analysis.images)
    || analysis.images.some((image) => !image || typeof image.url !== 'string' || !score(image.aiProbability, 1)
      || image.aiProbability === null || !Array.isArray(image.signals) || image.signals.some((signal) => typeof signal !== 'string'))
    // A null score is a private seller (#80); a missing notices list was saved before #80.
    || (analysis.trust !== null && (!analysis.trust || !score(analysis.trust.score, 100)
      || !Array.isArray(analysis.trust.checks) || analysis.trust.checks.some((check) => !check || typeof check.id !== 'string'
        || typeof check.passed !== 'boolean' || typeof check.message !== 'string')
      || !(analysis.trust.notices === undefined || (Array.isArray(analysis.trust.notices)
        && analysis.trust.notices.every((notice) => typeof notice === 'string')))))
    || (analysis.legal !== null && (!analysis.legal || typeof analysis.legal.summary !== 'string' || !Array.isArray(analysis.legal.citations)
      || analysis.legal.citations.some((citation) => !citation || ![citation.law, citation.article, citation.text, citation.link]
        .every((text) => typeof text === 'string'))))
    || !(analysis.photoSummary == null || typeof analysis.photoSummary === 'string')) invalid();
  return { entry, analysis: {
    analysisId: analysis.analysisId, status: 'done',
    images: analysis.images.map((image) => ({ url: image.url, aiProbability: image.aiProbability, signals: [...image.signals] })),
    trust: analysis.trust === null ? null : { score: analysis.trust.score,
      checks: analysis.trust.checks.map((check) => ({ id: check.id, passed: check.passed, message: check.message })),
      notices: [...(analysis.trust.notices ?? [])] },
    legal: analysis.legal === null ? null : savedLegal(analysis.legal),
    photoSummary: analysis.photoSummary ?? null,
  } };
}

// A structured legal report (#90) is kept only in the form normalizeLegalView accepts, so a
// reopened analysis shows the same sections as a live one and extra fields are dropped.
function savedLegal(legal: LegalReport): LegalReport {
  const report = { summary: legal.summary,
    citations: legal.citations.map((citation) => ({ law: citation.law, article: citation.article, text: citation.text, link: citation.link })) };
  const decoded = legalReportAdapter.decode(legal);
  if (decoded === null) return report;
  const view = normalizeLegalView(decoded);
  // Invalid structured data keeps only the flag, so the popup still shows its incomplete note.
  return (view ? { ...report, ...view } : { ...report, incomplete: true }) as LegalReport;
}
