import type { Citation } from './types';

// Frontend-only view models. These do not define the unfinished #99/#100 API.
export type SellerKind = 'trader' | 'private' | 'unknown';
export type LegalTopic = 'withdrawal' | 'guarantee' | 'complaints';
export interface CitedClaim {
  text: string;
  appliesTo: 'trader' | 'private' | 'all';
  citations: Citation[];
}
export interface LegalWarning extends CitedClaim { checkId: string }
export interface FlaggedClause {
  quote: string;
  explanation: string;
  appliesTo: CitedClaim['appliesTo'];
  citations: Citation[];
}
export interface LegalView {
  sellerKind: SellerKind;
  rights: Record<LegalTopic, CitedClaim[]>;
  warnings: LegalWarning[];
  terms: {
    status: 'unknown' | 'unreadable' | 'check-unavailable' | 'checked';
    clauses: FlaggedClause[];
    incomplete: boolean;
  };
  incomplete: boolean;
}

/** #90 currently requires the Romanian official legislation portal. No inferred URLs. */
export function legalSourceUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && url.hostname === 'legislatie.just.ro'
      && !url.username && !url.password && !url.port ? url.href : null;
  } catch { return null; }
}

function record(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
}
function text(value: unknown): value is string { return typeof value === 'string' && Boolean(value.trim()); }
function scope(value: unknown): value is CitedClaim['appliesTo'] { return value === 'trader' || value === 'private' || value === 'all'; }

function citations(value: unknown): Citation[] | null {
  if (!Array.isArray(value) || !value.length) return null;
  const result: Citation[] = [];
  for (const item of value) {
    const citation = record(item);
    const link = legalSourceUrl(citation?.link);
    if (!citation || !text(citation.law) || !text(citation.article) || !text(citation.text) || !link) return null;
    result.push({ law: citation.law, article: citation.article, text: citation.text, link });
  }
  return result;
}

function claim(value: unknown): CitedClaim | null {
  const data = record(value);
  const sources = citations(data?.citations);
  return data && text(data.text) && scope(data.appliesTo) && sources
    ? { text: data.text, appliesTo: data.appliesTo, citations: sources } : null;
}

/** Reject uncited findings and retain incomplete states instead of inventing a clean result. */
export function normalizeLegalView(value: unknown): LegalView | null {
  const data = record(value);
  if (!data) return null;
  if (data.sellerKind !== 'trader' && data.sellerKind !== 'private' && data.sellerKind !== 'unknown'
    && !record(data.rights) && !record(data.terms) && !Array.isArray(data.warnings)) return null;
  let incomplete = data.incomplete !== undefined && data.incomplete !== false;
  const sellerKind: SellerKind = data.sellerKind === 'trader' || data.sellerKind === 'private' ? data.sellerKind : 'unknown';
  if (data.sellerKind !== sellerKind) incomplete = true;
  const rightsData = record(data.rights);
  if (data.rights != null && !rightsData) incomplete = true;
  function claims(value: unknown): CitedClaim[] {
    if (value == null) return [];
    if (!Array.isArray(value)) { incomplete = true; return []; }
    return value.flatMap((item) => {
      const parsed = claim(item);
      if (!parsed) incomplete = true;
      return parsed ? [parsed] : [];
    });
  }
  const rights = { withdrawal: claims(rightsData?.withdrawal), guarantee: claims(rightsData?.guarantee), complaints: claims(rightsData?.complaints) };
  const warnings: LegalWarning[] = [];
  if (Array.isArray(data.warnings)) {
    for (const item of data.warnings) {
      const parsed = claim(item);
      const checkId = record(item)?.checkId;
      if (parsed && text(checkId)) warnings.push({ ...parsed, checkId });
      else incomplete = true;
    }
  } else if (data.warnings != null) incomplete = true;

  const termsData = record(data.terms);
  const terms: LegalView['terms'] = { status: 'unknown', clauses: [],
    incomplete: termsData?.incomplete !== undefined && termsData.incomplete !== false };
  if (termsData?.status === 'unreadable' || termsData?.status === 'check-unavailable') terms.status = termsData.status;
  else if (termsData?.status === 'checked') {
    if (!Array.isArray(termsData.clauses)) terms.incomplete = true;
    else {
      terms.status = 'checked';
      for (const item of termsData.clauses) {
        const clause = record(item);
        const sources = citations(clause?.citations);
        if (clause && text(clause.quote) && text(clause.explanation) && scope(clause.appliesTo) && sources) {
          terms.clauses.push({ quote: clause.quote, explanation: clause.explanation, appliesTo: clause.appliesTo, citations: sources });
        } else terms.incomplete = true;
      }
    }
  } else if (data.terms != null && termsData?.status !== 'unknown') terms.incomplete = true;
  return { sellerKind, rights, warnings, terms, incomplete };
}

export function appliesToSeller(item: Pick<CitedClaim, 'appliesTo'>, sellerKind: SellerKind): boolean {
  return item.appliesTo === 'all' || item.appliesTo === sellerKind;
}
