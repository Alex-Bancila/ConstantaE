import { useEffect, useRef, useState } from 'react';
import { formatNumber, getUiLanguage, t } from '@/lib/i18n';
import { AuthError, sendToBackground, type Message } from '@/lib/messages';
import type { SavedPageDetail, SavedPagesPage, SavedPageSummary } from '@/lib/saved-pages';
import type { AccountUser } from '@/lib/types';
import { AuthPanel } from '../popup/AuthPanel';
import { AnalysisResults, Icon } from '../popup/sections';

export default function SavedPages() {
  const [user, setUser] = useState<AccountUser | null>(null);
  const [signInRequest, setSignInRequest] = useState(0);
  const [list, setList] = useState<SavedPagesPage | null>(null);
  const [detail, setDetail] = useState<SavedPageDetail | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [history, setHistory] = useState<Array<string | null>>([]);
  const [confirmation, setConfirmation] = useState<SavedPageSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const account = useRef<AccountUser | null>(null);
  const activeRequest = useRef(0);
  const inFlight = useRef(false);
  const retry = useRef<(() => void) | null>(null);

  function sessionChanged(next: AccountUser | null) {
    if (account.current?.id !== next?.id) {
      activeRequest.current++;
      inFlight.current = false;
      setBusy(false);
      setList(null);
      setDetail(null);
      setConfirmation(null);
      setCursor(null);
      setHistory([]);
      setError(null);
      setNotice(null);
      retry.current = null;
    }
    account.current = next;
    setUser(next);
  }

  useEffect(() => {
    if (user) void load(null, []);
    return () => { activeRequest.current++; inFlight.current = false; };
  }, [user?.id]);

  async function run<T>(message: Message): Promise<T | undefined> {
    if (inFlight.current || !account.current) return undefined;
    inFlight.current = true;
    const request = ++activeRequest.current;
    setBusy(true);
    setError(null);
    try {
      const value = await sendToBackground<T>(message);
      return request === activeRequest.current ? value : undefined;
    } catch (failure) {
      if (request !== activeRequest.current) return undefined;
      if (failure instanceof AuthError && ['savedSignInRequired', 'authSessionExpired'].includes(failure.code)) {
        sessionChanged(null);
        setSignInRequest((value) => value + 1);
      }
      setError(failure instanceof AuthError ? failure.message : t('savedActionFailed'));
      return undefined;
    } finally {
      if (request === activeRequest.current) { inFlight.current = false; setBusy(false); }
    }
  }

  async function load(next: string | null, previous: Array<string | null>) {
    retry.current = () => void load(next, previous);
    const value = await run<SavedPagesPage>({ type: 'LIST_SAVED_ANALYSES', cursor: next });
    if (!value) return;
    // Deleting the last item of a later page returns to the first page.
    if (!value.items.length && previous.length) { await load(null, []); return; }
    setList(value);
    setCursor(next);
    setHistory(previous);
    setDetail(null);
    setConfirmation(null);
  }

  async function open(id: string) {
    retry.current = () => void open(id);
    const value = await run<SavedPageDetail>({ type: 'GET_SAVED_ANALYSIS', id });
    if (value) { setDetail(value); setConfirmation(null); }
  }

  async function remove(entry: SavedPageSummary) {
    retry.current = () => setConfirmation(entry);
    const value = await run<null>({ type: 'DELETE_SAVED_ANALYSIS', id: entry.id });
    if (value === undefined) return;
    setConfirmation(null);
    setList((current) => current && ({ ...current, items: current.items.filter((item) => item.id !== entry.id) }));
    setNotice(t('savedDeleted'));
    await load(cursor, history);
  }

  return <div className="saved-pages">
    <header className="saved-heading">
      <div><p className="header-caption">ConstantaE</p><h1>{t('savedPagesTitle')}</h1></div>
      {user && !detail && <button type="button" className="account-toggle" disabled={busy}
        onClick={() => void load(cursor, history)}>{t('savedRefresh')}</button>}
    </header>
    <main aria-busy={busy}>
      {busy && <p className="account-loading" role="status"><span className="loading-icon motion-safe:animate-spin"><Icon name="loader" size={18}/></span>{t('savedLoading')}</p>}
      {error && <div className="error-state" role="alert"><p>{error}</p>
        {user && retry.current && <button type="button" className="account-toggle" disabled={busy} onClick={() => retry.current?.()}>{t('tryAgain')}</button>}
      </div>}
      {notice && <p className="account-notice" role="status">{notice}</p>}
      {user && detail && <section className="saved-detail">
        <button type="button" className="account-toggle" onClick={() => setDetail(null)}>{t('savedBack')}</button>
        <h2>{detail.entry.title?.trim() || t('untitledListing')}</h2>
        <SavedMetadata entry={detail.entry}/>
        <AnalysisResults key={detail.entry.id} analysis={detail.analysis}/>
      </section>}
      {user && !detail && list && <>
        {!list.items.length ? history.length ? <p className="muted">{t('savedPageEmpty')}</p>
          : <section className="saved-empty"><h2>{t('savedEmptyTitle')}</h2><p>{t('savedEmptyDescription')}</p></section> :
          <ul className="saved-list" aria-label={t('savedPagesTitle')}>
            {list.items.map((entry) => <li key={entry.id} className="saved-card">
              <h2>{entry.title?.trim() || t('untitledListing')}</h2>
              <SavedMetadata entry={entry}/>
              <dl className="saved-scores">
                <div><dt>{t('highestAiEstimate')}</dt><dd>{entry.scores.imageProbability === null ? t('notAvailable') : `${formatNumber(Math.round(entry.scores.imageProbability * 100))}%`}</dd></div>
                <div><dt>{t('sellerScore')}</dt><dd>{entry.scores.sellerScore === null ? t('notAvailable') : `${formatNumber(entry.scores.sellerScore)}/100`}</dd></div>
                <div><dt>{t('legalSources')}</dt><dd>{entry.scores.legalSources === null ? t('notAvailable') : formatNumber(entry.scores.legalSources)}</dd></div>
              </dl>
              <div className="saved-actions">
                <button type="button" className="button button-secondary" disabled={busy} onClick={() => void open(entry.id)}>{t('savedOpen')}</button>
                <button type="button" className="account-toggle" disabled={busy} aria-label={t('savedDeleteLabel', entry.title?.trim() || t('untitledListing'))}
                  onClick={() => { setConfirmation(entry); setError(null); }}>{t('savedDelete')}</button>
              </div>
              {confirmation?.id === entry.id && <div className="saved-confirmation" role="group" aria-label={t('savedConfirmTitle')}>
                <p>{t('savedConfirmDescription')}</p><div className="saved-actions">
                  <button type="button" className="account-toggle" disabled={busy} onClick={() => setConfirmation(null)}>{t('savedCancel')}</button>
                  <button type="button" className="button button-secondary" disabled={busy} onClick={() => void remove(entry)}>{t('savedConfirmDelete')}</button>
                </div>
              </div>}
            </li>)}
          </ul>}
        {(history.length > 0 || list.nextCursor) && <nav className="saved-pagination" aria-label={t('savedPagination')}>
          <button type="button" className="account-toggle" disabled={busy || !history.length}
            onClick={() => void load(history[history.length - 1]!, history.slice(0, -1))}>{t('savedPrevious')}</button>
          <span>{t('savedPageNumber', formatNumber(history.length + 1))}</span>
          <button type="button" className="account-toggle" disabled={busy || !list.nextCursor || list.nextCursor === cursor}
            onClick={() => void load(list.nextCursor, [...history, cursor])}>{t('savedNext')}</button>
        </nav>}
      </>}
    </main>
    <AuthPanel onSessionChange={sessionChanged} signInRequest={signInRequest} signedOutHint={t('savedSignInPrompt')}/>
    <footer className="saved-footer">{t('legalDisclaimer')}</footer>
  </div>;
}

function SavedMetadata({ entry }: { entry: SavedPageSummary }) {
  let site = entry.site?.trim();
  if (!site) { try { site = new URL(entry.url).hostname; } catch { site = t('unknownSite'); } }
  const date = new Date(entry.savedAt);
  const formatted = Number.isFinite(date.getTime()) ? date.toLocaleString(getUiLanguage() === 'en' ? 'en-GB' : 'ro-RO',
    { dateStyle: 'medium', timeStyle: 'short' }) : t('notAvailable');
  return <div className="saved-metadata"><p>{site || t('unknownSite')}</p><p>{t('savedDate')} <time dateTime={entry.savedAt}>{formatted}</time></p></div>;
}
