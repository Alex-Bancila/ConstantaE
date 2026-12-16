import type { LegalReport } from './types';

/**
 * Maps the backend's legal report (#99/#100, `LegalReport` in backend/app/schemas.py) to the
 * input of normalizeLegalView in legal-view.ts. The backend already uses the same names
 * (sellerKind, rights, warnings with checkId, terms, incomplete), so the structured parts are
 * passed through and normalizeLegalView validates them; nothing is guessed or renamed here.
 *
 * A report with none of those fields comes from a backend older than #99/#100: decode returns
 * null and the popup shows only its summary and citations, with no notes about missing parts.
 */
export interface LegalReportAdapter { decode(report: LegalReport): unknown }

const STRUCTURED_FIELDS = ['sellerKind', 'rights', 'warnings', 'terms', 'incomplete'] as const;

export const legalReportAdapter: LegalReportAdapter = {
  decode(report) {
    const data = report as unknown as Record<string, unknown>;
    if (!STRUCTURED_FIELDS.some((field) => data[field] !== undefined)) return null;
    return Object.fromEntries(STRUCTURED_FIELDS.map((field) => [field, data[field]]));
  },
};
