import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { browser } from 'wxt/browser';
import { validateAuthCredentials } from '@/lib/auth-validation';
import { t } from '@/lib/i18n';
import { AuthError, sendToBackground, type Message } from '@/lib/messages';
import type { AccountUser, AuthErrorCode } from '@/lib/types';
import { Icon } from './sections';

export function AuthPanel({ onSessionChange, signInRequest = 0, signedOutRequest = 0, signedOutHint, compact = false,
  children, footer }: {
  onSessionChange?: (user: AccountUser | null) => void;
  signInRequest?: number;
  /** Increment after the account was removed elsewhere (for example, deleted) to show the signed-out state. */
  signedOutRequest?: number;
  signedOutHint?: string;
  compact?: boolean;
  children?: ReactNode;
  /** Shown at the end of the panel, for example account data actions on the options page. */
  footer?: ReactNode;
} = {}) {
  const [user, setUser] = useState<AccountUser | null>(null);
  const [mode, setMode] = useState<'login' | 'signup' | null>(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(true);
  const [restoring, setRestoring] = useState(true);
  const [error, setError] = useState<AuthErrorCode | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const activeRequest = useRef(0);
  const inFlight = useRef(false);
  const initialSession = useRef<Promise<AccountUser | null> | null>(null);
  const sessionCallback = useRef(onSessionChange);
  sessionCallback.current = onSessionChange;

  useEffect(() => {
    const listener = (message: Message, sender: { id?: string; url?: string; tab?: unknown }) => {
      if (message.type !== 'SESSION_CHANGED' || sender.id !== browser.runtime.id || sender.tab
        || (sender.url && sender.url !== browser.runtime.getURL('/background.js'))) return;
      setUser(message.user);
      sessionCallback.current?.(message.user);
      if (!inFlight.current) { setMode(null); setError(null); setSignedOut(false); }
      if (message.expired) { setMode('login'); setError('authSessionExpired'); }
    };
    browser.runtime.onMessage.addListener(listener);
    return () => browser.runtime.onMessage.removeListener(listener);
  }, []);

  useEffect(() => {
    if (!signInRequest) return;
    setUser(null);
    sessionCallback.current?.(null);
    setMode('login');
    setPassword('');
    setError((current) => current === 'authSessionExpired' ? current : null);
    setSignedOut(false);
  }, [signInRequest]);

  useEffect(() => {
    if (!signedOutRequest) return;
    activeRequest.current++;
    inFlight.current = false;
    setUser(null);
    sessionCallback.current?.(null);
    setMode(null);
    setPassword('');
    setError(null);
    setSignedOut(false);
    setBusy(false);
    setRestoring(false);
  }, [signedOutRequest]);

  useEffect(() => {
    // StrictMode repeats effects in development; share the initial restore request.
    initialSession.current ??= sendToBackground<AccountUser | null>({ type: 'GET_ME' });
    void run({ type: 'GET_ME' }, initialSession.current);
    return () => { activeRequest.current++; inFlight.current = false; };
  }, []);

  async function run(message: Message, pending?: Promise<AccountUser | null>) {
    if (inFlight.current) return;
    inFlight.current = true;
    const request = ++activeRequest.current;
    setBusy(true);
    setError(null);
    setSignedOut(false);
    try {
      const account = await (pending ?? sendToBackground<AccountUser | null>(message));
      if (request !== activeRequest.current) return;
      setUser(account);
      sessionCallback.current?.(account);
      setMode(null);
      setSignedOut(message.type === 'LOG_OUT');
    } catch (failure) {
      if (request !== activeRequest.current) return;
      const code = failure instanceof AuthError ? failure.code : 'authServerError';
      setError(code);
      if (message.type === 'GET_ME') sessionCallback.current?.(null);
      if (code === 'authSessionExpired') {
        setUser(null);
        sessionCallback.current?.(null);
        setMode('login');
      }
    } finally {
      if (request === activeRequest.current) {
        inFlight.current = false;
        setPassword('');
        setBusy(false);
        setRestoring(false);
      }
    }
  }

  function changeMode(next: 'login' | 'signup' | null) {
    setMode(next);
    setPassword('');
    setError(null);
    setSignedOut(false);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const credentials = { email, password };
    const invalid = validateAuthCredentials(credentials);
    if (invalid) {
      setError(invalid);
      return;
    }
    void run({ type: mode === 'signup' ? 'SIGN_UP' : 'LOG_IN', credentials });
    setPassword('');
  }

  return (
    <section className={`account-panel${compact ? ' account-panel-compact' : ''}`} aria-labelledby="account-heading" aria-busy={busy}>
      <div className="account-heading">
        <h2 id="account-heading">{t('authAccountTitle')}</h2>
        {!restoring && !user && <button type="button" className="account-toggle" disabled={busy}
          aria-expanded={mode !== null} aria-controls="account-form"
          onClick={() => changeMode(mode ? null : 'login')}>{t(mode ? 'authCloseForm' : 'authSignIn')}</button>}
      </div>
      {children}
      {busy && <p className="account-loading" role="status"><span className="loading-icon motion-safe:animate-spin"><Icon name="loader" size={16}/></span>{t(restoring ? 'authCheckingSession' : 'authWorking')}</p>}
      {user && <div className="account-summary">
        <p>{t('authSignedInAs', user.email)}</p>
        <button type="button" className="button button-secondary" disabled={busy}
          onClick={() => void run({ type: 'LOG_OUT' })}>{t('authSignOut')}</button>
      </div>}
      {error && <p id="account-error" className="account-error" role="alert">{t(error)}</p>}
      {signedOut && <p className="account-notice" role="status">{t('authSignedOut')}</p>}
      {!restoring && !user && (!compact || mode !== null) && <p className="account-hint">{signedOutHint ?? t('authAnonymousHint')}</p>}
      {!user && error && mode === null && <button type="button" className="account-toggle" disabled={busy}
        onClick={() => void run({ type: 'GET_ME' })}>{t('authRetrySession')}</button>}
      {!restoring && !user && mode && <form id="account-form" className="account-form" onSubmit={submit} noValidate>
        <label htmlFor="account-email">{t('authEmailLabel')}</label>
        <input id="account-email" name="email" type="email" autoComplete="email" required autoFocus
          value={email} disabled={busy} aria-invalid={error === 'authInvalidEmail'}
          aria-describedby={error ? 'account-error' : undefined}
          onChange={(event) => { setEmail(event.currentTarget.value); setError(null); }}/>
        <label htmlFor="account-password">{t('authPasswordLabel')}</label>
        <input id="account-password" name="password" type="password" required
          autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
          value={password} disabled={busy} aria-invalid={error === 'authInvalidPassword'}
          aria-describedby={error ? 'account-password-hint account-error' : 'account-password-hint'}
          onChange={(event) => { setPassword(event.currentTarget.value); setError(null); }}/>
        <p id="account-password-hint" className="account-hint">{t('authPasswordHint')}</p>
        <button type="submit" className="button button-primary" disabled={busy}>{t(mode === 'signup' ? 'authSignUp' : 'authSignIn')}</button>
        <button type="button" className="account-toggle" disabled={busy}
          onClick={() => changeMode(mode === 'signup' ? 'login' : 'signup')}>{t(mode === 'signup' ? 'authSwitchToLogin' : 'authSwitchToSignup')}</button>
      </form>}
      {footer}
    </section>
  );
}
