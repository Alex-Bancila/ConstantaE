import { browser } from 'wxt/browser';
import { t } from './i18n';
import type { AccountUser, AuthCredentials, AuthErrorCode, ImageResult, PageData } from './types';

/** Every message the parts of the extension send each other. */
export type Message =
  | { type: 'EXTRACT_PAGE' } // popup -> content script
  | { type: 'SHOW_BADGES'; images: ImageResult[] } // popup -> content script
  | { type: 'ANALYZE'; page: PageData } // popup -> background
  | { type: 'GET_ANALYSIS'; analysisId: string } // popup -> background
  | { type: 'SIGN_UP'; credentials: AuthCredentials }
  | { type: 'LOG_IN'; credentials: AuthCredentials }
  | { type: 'LOG_OUT' }
  | { type: 'GET_ME' }
  | { type: 'SAVE_ANALYSIS'; analysisId: string }
  | { type: 'LIST_SAVED_ANALYSES'; cursor: string | null }
  | { type: 'GET_SAVED_ANALYSIS'; id: string }
  | { type: 'DELETE_SAVED_ANALYSIS'; id: string }
  | { type: 'EXPORT_ACCOUNT' }
  | { type: 'DELETE_ACCOUNT' }
  | { type: 'SESSION_CHANGED'; user: AccountUser | null; expired?: boolean };

export class AuthError extends Error {
  constructor(public readonly code: AuthErrorCode) {
    super(t(code));
    this.name = 'AuthError';
  }
}

/** Errors can't cross the message boundary, so replies carry them as data. */
export type Reply<T> = { ok: true; data: T } | { ok: false; error: string; code?: AuthErrorCode };

/** Runs `work` in a message listener and sends its result or error back. */
export async function reply<T>(
  work: () => T | Promise<T>,
  sendResponse: (reply: Reply<T>) => void,
): Promise<void> {
  try {
    sendResponse({ ok: true, data: await work() });
  } catch (error) {
    sendResponse(error instanceof AuthError
      ? { ok: false, error: error.message, code: error.code }
      : { ok: false, error: errorMessage(error) });
  }
}

export async function sendToBackground<T>(message: Message): Promise<T> {
  return unwrap<T>(await browser.runtime.sendMessage(message));
}

export async function sendToTab<T>(tabId: number, message: Message): Promise<T> {
  return unwrap<T>(await browser.tabs.sendMessage(tabId, message));
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function unwrap<T>(reply: Reply<T> | undefined): T {
  if (!reply) throw new Error(t('errorNoReply'));
  if (!reply.ok) {
    if (reply.code) throw new AuthError(reply.code);
    throw new Error(reply.error);
  }
  return reply.data;
}
