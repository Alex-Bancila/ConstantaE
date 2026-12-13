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

/** Language for user-facing text the backend writes back (e.g. photoSummary). */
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
  /** Defaults to 'ro' if the content script omits it. */
  language?: Language;
}

export interface ImageResult {
  url: string;
  /** 0 = surely a real photo, 1 = surely AI-generated. */
  aiProbability: number;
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

// Provisional account contract from PR #112; analysis contracts above are unchanged.
export interface AuthCredentials {
  email: string;
  password: string;
}

export interface AccountUser {
  id: string;
  email: string;
  createdAt?: string;
}

export type AuthErrorCode =
  | 'authInvalidEmail' | 'authInvalidPassword' | 'authInvalidCredentials'
  | 'authEmailTaken' | 'authInvalidInput' | 'authRateLimited'
  | 'authNetworkError' | 'authServerError' | 'authInvalidResponse'
  | 'authSessionExpired' | 'authSecureConnectionRequired'
  | 'authStorageError' | 'authRequestNotAllowed';
