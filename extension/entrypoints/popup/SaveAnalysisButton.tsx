import { useEffect, useRef, useState } from 'react';
import { t } from '@/lib/i18n';
import { AuthError, sendToBackground } from '@/lib/messages';
import type { AccountUser } from '@/lib/types';
import { Icon } from './sections';

export function SaveAnalysisButton({ analysisId, user, onSignIn, mock = false }: {
  analysisId: string; user: AccountUser | null | undefined; onSignIn: () => void; mock?: boolean;
}) {
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [error, setError] = useState<string | null>(null);
  const request = useRef(0);
  const inFlight = useRef(false);
  useEffect(() => () => { request.current++; }, []);

  async function save() {
    if (inFlight.current || state === 'saved' || user === undefined || mock) return;
    if (!user) { setError(t('savedSignInPrompt')); onSignIn(); return; }
    const current = ++request.current;
    inFlight.current = true;
    setState('saving');
    setError(null);
    try {
      await sendToBackground<null>({ type: 'SAVE_ANALYSIS', analysisId });
      if (request.current === current) setState('saved');
    } catch (failure) {
      if (request.current !== current) return;
      setState('idle');
      setError(failure instanceof AuthError ? failure.message : t('savedActionFailed'));
      if (failure instanceof AuthError && ['savedSignInRequired', 'authSessionExpired'].includes(failure.code)) onSignIn();
    } finally {
      if (request.current === current) inFlight.current = false;
    }
  }

  return <section className="save-analysis" aria-label={t('savedSave')} aria-busy={state === 'saving'}>
    <button type="button" className="button button-secondary" disabled={user === undefined || mock || state !== 'idle'} onClick={() => void save()}>
      {state === 'saving' && <span className="loading-icon motion-safe:animate-spin"><Icon name="loader" size={16}/></span>}
      {t(state === 'saved' ? 'savedSuccess' : state === 'saving' ? 'savedSaving' : 'savedSave')}
    </button>
    {mock && <p className="account-hint">{t('savedMockUnavailable')}</p>}
    {/* The button already says it visibly; this announces it to screen readers. */}
    {state === 'saved' && <p className="sr-only" role="status">{t('savedSuccess')}</p>}
    {error && <p className="account-error" role="alert">{error}</p>}
  </section>;
}
