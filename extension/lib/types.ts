// The API contract with the backend. Keep in sync with backend/app/schemas.py,
// docs/api-contract.md and shared/*.json.

export interface Seller {
  name: string | null;
  cui: string | null;
}

export interface LegalLinks {
  anpc: boolean;
  sol: boolean;
}

/**
 * Language of the prose the backend writes back: trust messages and notices,
 * photoSummary, the legal report and API error details. Image signals stay English codes
 * (see ImageResult). Any other value is rejected with 422.
 */
export type Language = 'ro' | 'en';

/** What the content script extracts from a product page. */
export interface PageData {
  url: string;
  site: string | null;
  sellerType: 'shop' | 'business' | 'private' | null;
  title: string | null;
  price: number | null;
  currency: string | null;
  images: string[];
  seller: Seller;
  legalLinks: LegalLinks;
  hasReturnPolicy: boolean;
  /** Text of the shop's return policy and terms pages (up to 20000 characters); null or absent if not readable. */
  policyText?: string | null;
  /** The popup sets it to the browser UI language; the backend uses 'ro' when it is missing. */
  language?: Language;
}

export interface ImageResult {
  url: string;
  /** 0 = surely a real photo, 1 = surely AI-generated. */
  aiProbability: number;
  /** Canonical English codes in every language; translate them for display (lib/signals.ts). */
  signals: string[];
}

export interface TrustCheck {
  id: string;
  passed: boolean;
  message: string;
}

export interface TrustReport {
  /** 0-100, higher is more trustworthy; null when there is not enough seller evidence. */
  score: number | null;
  checks: TrustCheck[];
  notices: string[];
}

export interface Citation {
  law: string;
  article: string;
  /** The article text, always in Romanian (the only authoritative version). */
  text: string;
  link: string;
}

/** trader = shop or business; consumer law only applies to traders. */
export type SellerKind = 'trader' | 'private' | 'unknown';
export type AppliesTo = 'trader' | 'private' | 'all';

/** One plain-language statement in the request language, with the articles it is based on. */
export interface CitedClaim {
  text: string;
  appliesTo: AppliesTo;
  /** Never empty. */
  citations: Citation[];
}

/** What the law says about one failed trust check. */
export interface LegalWarning extends CitedClaim {
  checkId: string;
}

export interface LegalRights {
  withdrawal: CitedClaim[];
  guarantee: CitedClaim[];
  complaints: CitedClaim[];
}

/** A clause of the shop's terms that breaks consumer law. */
export interface FlaggedClause {
  /** The clause as it appears in the page's policyText. */
  quote: string;
  /** Why it breaks the law, in the request language. */
  explanation: string;
  appliesTo: AppliesTo;
  /** Never empty. */
  citations: Citation[];
}

/**
 * unknown: not checked (private seller); unreadable: no policyText was sent;
 * check-unavailable: the check failed; checked: `clauses` is the result (may be empty).
 */
export type TermsStatus = 'unknown' | 'unreadable' | 'check-unavailable' | 'checked';

export interface TermsAssessment {
  status: TermsStatus;
  clauses: FlaggedClause[];
  incomplete: boolean;
}

export interface LegalReport {
  /** All claims in one text, citations inline, e.g. "... (OUG 34/2014, art. 9)". */
  summary: string;
  /** Every article cited anywhere in the report. */
  citations: Citation[];
  // The fields below are always sent since #99, but results saved before it lack them.
  sellerKind?: SellerKind;
  rights?: LegalRights;
  warnings?: LegalWarning[];
  /** The shop's return policy and terms checked against the law. */
  terms?: TermsAssessment;
  /** True when part of the report could not be generated (e.g. the LLM failed). */
  incomplete?: boolean;
}

export type AnalysisStatus = 'pending' | 'done' | 'failed';

export interface AnalysisResponse {
  analysisId: string;
  status: AnalysisStatus;
  images: ImageResult[];
  trust: TrustReport | null;
  legal: LegalReport | null;
  /**
   * One to three sentences explaining the photo verdict for the whole listing,
   * in the request language. null when there are no photos to summarise.
   */
  photoSummary: string | null;
}

// Account contract (docs/api-contract.md, backend issue #78).
export interface AuthCredentials {
  email: string;
  password: string;
}

export interface AccountUser {
  id: string;
  email: string;
  /** ISO 8601, UTC. Returned by GET /me, not by sign-up or log-in. */
  createdAt?: string;
}

/** GET /me/export (#84): everything stored for the account, saved as a file by the options page. */
export interface AccountExport {
  /** ISO 8601, UTC. */
  exportedAt: string;
  user: AccountUser;
  /** Each saved page with its full saved result, newest first. Kept as the backend sent it. */
  savedAnalyses: unknown[];
}

/** Response of POST /auth/signup (201) and POST /auth/login (200). */
export interface AuthResponse {
  /** The session token. Shown only this once; send it as `Authorization: Bearer`. */
  token: string;
  /** When the token stops working (ISO 8601, UTC). */
  expiresAt: string;
  user: AccountUser;
}

export interface SaveAnalysisRequest {
  analysisId: string;
}

export interface SavedAnalysisScores {
  imageProbability: number | null;
  sellerScore: number | null;
  legalSources: number | null;
}

export interface SavedAnalysisSummary {
  id: string;
  analysisId: string;
  url: string;
  title: string | null;
  site: string | null;
  savedAt: string;
  scores: SavedAnalysisScores;
}

export interface SavedAnalysisList {
  items: SavedAnalysisSummary[];
  nextCursor: string | null;
}

export interface SavedAnalysis {
  entry: SavedAnalysisSummary;
  analysis: AnalysisResponse;
}

export type AuthErrorCode =
  | 'authInvalidEmail' | 'authInvalidPassword' | 'authInvalidCredentials'
  | 'authEmailTaken' | 'authInvalidInput' | 'authRateLimited'
  | 'authNetworkError' | 'authServerError' | 'authInvalidResponse'
  | 'authSessionExpired' | 'authSecureConnectionRequired'
  | 'authStorageError' | 'authRequestNotAllowed'
  | 'savedSignInRequired' | 'savedUnavailable' | 'savedNotFound'
  | 'savedInvalidResponse' | 'savedInvalidRequest' | 'savedNotFinished' | 'savedExpired'
  | 'accountSignInRequired';
