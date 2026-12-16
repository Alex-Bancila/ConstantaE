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
  text: string;
  link: string;
}

export interface LegalReport {
  summary: string;
  citations: Citation[];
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
  | 'savedInvalidResponse' | 'savedInvalidRequest' | 'savedNotFinished' | 'savedExpired';
