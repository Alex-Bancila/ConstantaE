import { browser } from 'wxt/browser';
import { validateAuthCredentials } from './auth-validation';
import { getUiLanguage, t } from './i18n';
import { AuthError } from './messages';
import { mockAnalysis } from './mock';
import { savedPagesContract } from './saved-pages-contract';
import { savedDetail, savedList, validSavedId, type SavedPageDetail, type SavedPagesPage } from './saved-pages';
import type { AccountExport, AccountUser, AnalysisResponse, AuthCredentials, AuthErrorCode, PageData } from './types';

export const API_URL = import.meta.env.WXT_API_URL ?? 'http://localhost:8000';
const USE_MOCK = import.meta.env.WXT_USE_MOCK === 'true';

export async function analyzePage(page: PageData): Promise<AnalysisResponse> {
  if (USE_MOCK) return mockAnalysis(page);
  return request<AnalysisResponse>('/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(page),
  });
}

export async function getAnalysis(analysisId: string): Promise<AnalysisResponse> {
  if (USE_MOCK) throw new Error(t('errorMockPending'));
  return request<AnalysisResponse>(`/analyze/${encodeURIComponent(analysisId)}`);
}

/** Error details from the backend follow this header; analysis texts follow PageData.language (#81). */
function withLanguage(headers?: HeadersInit): Headers {
  const result = new Headers(headers);
  result.set('Accept-Language', getUiLanguage());
  return result;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers: withLanguage(init?.headers) });
  } catch {
    throw new Error(t('errorBackendUnreachable', API_URL));
  }
  if (!response.ok) throw new Error(t('errorBackendHttp', [String(response.status), path]));
  return (await response.json()) as T;
}

// This module is imported only by the background worker, never by popup/content code.
const SESSION_KEY = 'sessionToken';
let storageReady: Promise<void> | undefined;

export function initializeAuthStorage(): Promise<void> {
  storageReady ??= Promise.resolve()
    .then(() => browser.storage.local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' }))
    .catch(() => {
      storageReady = undefined;
      throw new AuthError('authStorageError');
    });
  return storageReady;
}

async function savedToken(): Promise<string | null> {
  await initializeAuthStorage();
  try {
    const stored = await browser.storage.local.get(SESSION_KEY);
    return typeof stored[SESSION_KEY] === 'string' && stored[SESSION_KEY] ? stored[SESSION_KEY] : null;
  } catch {
    throw new AuthError('authStorageError');
  }
}

async function clearSession(): Promise<void> {
  try {
    await browser.storage.local.remove(SESSION_KEY);
  } catch {
    throw new AuthError('authStorageError');
  }
}

function accountUser(data: unknown): AccountUser {
  const user = data as Partial<AccountUser> | null;
  if (!user || typeof user.id !== 'string' || !user.id
    || typeof user.email !== 'string' || !user.email) {
    throw new AuthError('authInvalidResponse');
  }
  // Return public fields only, even if a backend accidentally includes extra fields.
  return { id: user.id, email: user.email,
    ...(typeof user.createdAt === 'string' ? { createdAt: user.createdAt } : {}) };
}

async function authRequest(path: string, init: RequestInit, token?: string,
  options: { ignoreBody?: boolean; errors?: Partial<Record<number, AuthErrorCode>> } = {}): Promise<unknown> {
  let url: URL;
  try {
    url = new URL(API_URL);
  } catch {
    throw new AuthError('authSecureConnectionRequired');
  }
  const loopbackHttp = url.protocol === 'http:'
    && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (url.username || url.password || (url.protocol !== 'https:' && !loopbackHttp)) {
    throw new AuthError('authSecureConnectionRequired');
  }
  const headers = withLanguage(init.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15_000);
  try {
    const response = await fetch(`${API_URL.replace(/\/$/, '')}${path}`, {
      ...init, headers, signal: controller.signal, redirect: 'error', credentials: 'omit', cache: 'no-store',
    });
    if (!response.ok) {
      if (response.status === 401 && token) {
        // A missing/revoked server session already satisfies a logout request.
        if (path === '/auth/logout') return null;
        await clearSession();
        throw new AuthError('authSessionExpired');
      }
      if (response.status === 401) throw new AuthError('authInvalidCredentials');
      const code = options.errors?.[response.status];
      if (code) throw new AuthError(code);
      if (response.status === 409) throw new AuthError('authEmailTaken');
      if (response.status === 422) throw new AuthError('authInvalidInput');
      if (response.status === 429) throw new AuthError('authRateLimited');
      throw new AuthError('authServerError');
    }
    if (response.status === 204 || options.ignoreBody) return null;
    try {
      return await response.json();
    } catch {
      throw new AuthError('authInvalidResponse');
    }
  } catch (error) {
    // Never forward server bodies, fetch diagnostics, credentials or headers to the popup.
    if (error instanceof AuthError) throw error;
    throw new AuthError('authNetworkError');
  } finally {
    clearTimeout(timeout);
  }
}

async function authenticate(path: string, credentials: AuthCredentials): Promise<AccountUser> {
  const invalid = validateAuthCredentials(credentials);
  if (invalid) throw new AuthError(invalid);
  await initializeAuthStorage();
  const data = await authRequest(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: credentials.email.trim().toLowerCase(), password: credentials.password }),
  }) as { token?: unknown; expiresAt?: unknown; user?: unknown } | null;
  if (!data || typeof data.token !== 'string' || !/^[\x21-\x7e]+$/.test(data.token)
    || typeof data.expiresAt !== 'string' || !Number.isFinite(Date.parse(data.expiresAt))) {
    throw new AuthError('authInvalidResponse');
  }
  const user = accountUser(data.user);
  try {
    await browser.storage.local.set({ [SESSION_KEY]: data.token });
  } catch {
    throw new AuthError('authStorageError');
  }
  return user;
}

export function signUp(credentials: AuthCredentials): Promise<AccountUser> {
  return authenticate('/auth/signup', credentials);
}

export function logIn(credentials: AuthCredentials): Promise<AccountUser> {
  return authenticate('/auth/login', credentials);
}

export async function getMe(): Promise<AccountUser | null> {
  const token = await savedToken();
  if (!token) return null;
  return accountUser(await authRequest('/me', { method: 'GET' }, token));
}

export async function logOut(): Promise<null> {
  const token = await savedToken();
  try {
    if (token) await authRequest('/auth/logout', { method: 'POST' }, token);
  } catch {
    // Server revocation is best effort; local cleanup determines logout success.
  }
  await clearSession();
  return null;
}

async function savedPagesToken(): Promise<string> {
  const token = await savedToken();
  if (!token) throw new AuthError('savedSignInRequired');
  return token;
}

function checkedId(id: string): string {
  if (!validSavedId(id)) throw new AuthError('savedInvalidRequest');
  return encodeURIComponent(id);
}

export async function saveAnalysis(analysisId: string): Promise<null> {
  checkedId(analysisId);
  const token = await savedPagesToken();
  // 201 saves it, 200 means it was already saved. 404: the analysis expired (results are
  // kept for 24 hours) or is unknown; 409: it has not finished, or it failed.
  await authRequest('/me/analyses', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ analysisId }) }, token,
  { ignoreBody: true, errors: { 404: 'savedExpired', 409: 'savedNotFinished', 422: 'savedInvalidRequest' } });
  return null;
}

export async function listSavedAnalyses(cursor: string | null): Promise<SavedPagesPage> {
  const token = await savedPagesToken();
  if (!(cursor === null || (typeof cursor === 'string' && Boolean(cursor) && cursor.length <= 2048))) {
    throw new AuthError('savedInvalidRequest');
  }
  const query = new URLSearchParams(savedPagesContract.listParams(cursor)).toString();
  const payload = await authRequest(`/me/analyses${query ? `?${query}` : ''}`, { method: 'GET' }, token,
    // 404 here means a backend without saved pages (older than #142).
    { errors: { 404: 'savedUnavailable', 422: 'savedInvalidRequest' } });
  return savedList(savedPagesContract.decodeList(payload));
}

export async function getSavedAnalysis(id: string): Promise<SavedPageDetail> {
  const encoded = checkedId(id);
  const token = await savedPagesToken();
  const payload = await authRequest(`/me/analyses/${encoded}`, { method: 'GET' }, token,
    { errors: { 404: 'savedNotFound' } });
  const detail = savedDetail(savedPagesContract.decodeDetail(payload));
  if (detail.entry.id !== id) throw new AuthError('savedInvalidResponse');
  return detail;
}

async function accountToken(): Promise<string> {
  const token = await savedToken();
  if (!token) throw new AuthError('accountSignInRequired');
  return token;
}

export async function exportAccount(): Promise<AccountExport> {
  const token = await accountToken();
  const data = await authRequest('/me/export', { method: 'GET' }, token) as Partial<AccountExport> | null;
  if (!data || typeof data.exportedAt !== 'string' || !Array.isArray(data.savedAnalyses)) {
    throw new AuthError('authInvalidResponse');
  }
  // Only the documented fields; the session token is never part of the reply.
  return { exportedAt: data.exportedAt, user: accountUser(data.user), savedAnalyses: data.savedAnalyses };
}

/** DELETE /me: removes the account, its sessions and saved pages, then the local session. */
export async function deleteAccount(): Promise<null> {
  const token = await accountToken();
  await authRequest('/me', { method: 'DELETE' }, token, { ignoreBody: true });
  await clearSession();
  return null;
}

export async function deleteSavedAnalysis(id: string): Promise<null> {
  const encoded = checkedId(id);
  const token = await savedPagesToken();
  await authRequest(`/me/analyses/${encoded}`, { method: 'DELETE' }, token,
    { ignoreBody: true, errors: { 404: 'savedNotFound' } });
  return null;
}
