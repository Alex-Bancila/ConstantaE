import { useEffect, useRef, useState } from 'react';
import { formatNumber, getUiLanguage, t } from '@/lib/i18n';
import { AuthError, sendToBackground, type Message } from '@/lib/messages';
import type { SavedPageDetail, SavedPagesPage, SavedPageSummary } from '@/lib/saved-pages';
import type { AccountExport, AccountUser, AuthErrorCode } from '@/lib/types';
import { AuthPanel } from '../popup/AuthPanel';
import { AnalysisResults, Icon } from '../popup/sections';

/** Errors after which the account is signed out and the sign-in form is shown. */
const signedOutCodes: AuthErrorCode[] = ['savedSignInRequired', 'accountSignInRequired', 'authSessionExpired'];
type AccountFocus = 'export' | 'delete' | 'cancel' | 'notice';

/** Local date, so the file name matches the day the user exported it. */
function exportFileName(now = new Date()): string {
  const date = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, '0')).join('-');
  return `constantae-export-${date}.json`;
}

/** Saves the export from this page with a Blob and <a download>; no downloads permission is needed. */
function saveExport(doc: Document, data: AccountExport) {
  const view = doc.defaultView!;
  const url = view.URL.createObjectURL(new view.Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const link = doc.createElement('a');
  link.href = url;
  link.download = exportFileName();
  link.hidden = true;
  doc.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    // Revoking at once can cancel the download in some browsers.
    view.setTimeout(() => view.URL.revokeObjectURL(url), 10_000);
  }
}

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
  const [signedOutRequest, setSignedOutRequest] = useState(0);
  const [accountTask, setAccountTask] = useState<'export' | 'delete' | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [accountError, setAccountError] = useState<string | null>(null);
  const [accountNotice, setAccountNotice] = useState<string | null>(null);
  const accountRequest = useRef(0);
  const accountInFlight = useRef(false);
  const focusAfter = useRef<AccountFocus | null>(null);
  const exportButton = useRef<HTMLButtonElement>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const accountNoticeText = useRef<HTMLParagraphElement>(null);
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
      accountRequest.current++;
      accountInFlight.current = false;
      setAccountTask(null);
      setConfirmingDelete(false);
      setAccountError(null);
      setAccountNotice(null);
    }
    account.current = next;
    setUser(next);
  }

  /** Like the other account calls: a missing or rejected session shows the signed-out state. */
  function endSession(failure: unknown): boolean {
    if (!(failure instanceof AuthError && signedOutCodes.includes(failure.code))) return false;
    sessionChanged(null);
    setSignInRequest((value) => value + 1);
    setError(failure.message);
    return true;
  }

  useEffect(() => {
    // Move focus once the element exists and is enabled again.
    const target = focusAfter.current;
    if (!target) return;
    const element = { export: exportButton, delete: deleteButton, cancel: cancelButton, notice: accountNoticeText }[target].current;
    if (element && !(element as HTMLButtonElement).disabled) {
      element.focus();
      focusAfter.current = null;
    }
  });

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
      if (!endSession(failure)) setError(failure instanceof AuthError ? failure.message : t('savedActionFailed'));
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

  async function exportData(doc: Document) {
    if (accountInFlight.current || !account.current) return;
    accountInFlight.current = true;
    const request = ++accountRequest.current;
    setAccountTask('export');
    setConfirmingDelete(false);
    setAccountError(null);
    setAccountNotice(null);
    try {
      const data = await sendToBackground<AccountExport>({ type: 'EXPORT_ACCOUNT' });
      if (request !== accountRequest.current) return;
      saveExport(doc, data);
      setAccountNotice(t('accountExported'));
    } catch (failure) {
      if (request !== accountRequest.current || endSession(failure)) return;
      setAccountError(failure instanceof AuthError ? failure.message : t('savedActionFailed'));
    } finally {
      if (request === accountRequest.current) {
        focusAfter.current = 'export';
        accountInFlight.current = false;
        setAccountTask(null);
      }
    }
  }

  async function deleteAccount() {
    const deleting = account.current;
    if (accountInFlight.current || !deleting) return;
    accountInFlight.current = true;
    const request = ++accountRequest.current;
    setAccountTask('delete');
    setAccountError(null);
    setAccountNotice(null);
    try {
      await sendToBackground<null>({ type: 'DELETE_ACCOUNT' });
      // The background also announces the signed-out session, before or after this reply.
      if (account.current && account.current.id !== deleting.id) return;
      sessionChanged(null);
      setSignedOutRequest((value) => value + 1);
      setAccountNotice(t('accountDeleted'));
      focusAfter.current = 'notice';
    } catch (failure) {
      if (request !== accountRequest.current || endSession(failure)) return;
      setAccountError(failure instanceof AuthError ? failure.message : t('savedActionFailed'));
      focusAfter.current = 'cancel';
    } finally {
      if (request === accountRequest.current) {
        accountInFlight.current = false;
        setAccountTask(null);
      }
    }
  }

  const accountData = <>
    {user && <div className="account-data" aria-busy={accountTask !== null}>
      <h3>{t('accountDataTitle')}</h3>
      <p className="account-hint">{t('accountDataHint')}</p>
      <div className="account-data-actions">
        <button ref={exportButton} type="button" className="button button-secondary" disabled={accountTask !== null}
          onClick={(event) => void exportData(event.currentTarget.ownerDocument)}>{t('accountExport')}</button>
        <button ref={deleteButton} type="button" className="button button-danger" disabled={accountTask !== null}
          aria-expanded={confirmingDelete} aria-controls="account-delete-confirmation"
          onClick={() => {
            focusAfter.current = 'cancel';
            setConfirmingDelete(true);
            setAccountError(null);
            setAccountNotice(null);
          }}>{t('accountDelete')}</button>
      </div>
      {confirmingDelete && <div id="account-delete-confirmation" className="account-confirmation" role="group"
        aria-labelledby="account-delete-warning">
        <p id="account-delete-warning">{t('accountDeleteWarning')}</p>
        <div className="account-data-actions">
          <button ref={cancelButton} type="button" className="account-toggle" disabled={accountTask !== null}
            onClick={() => { focusAfter.current = 'delete'; setConfirmingDelete(false); setAccountError(null); }}>{t('accountCancel')}</button>
          <button type="button" className="button button-danger-solid" disabled={accountTask !== null}
            onClick={() => void deleteAccount()}>{t('accountConfirmDelete')}</button>
        </div>
      </div>}
      {accountTask && <p className="account-loading" role="status"><span className="loading-icon motion-safe:animate-spin"><Icon name="loader" size={16}/></span>{t(accountTask === 'export' ? 'accountExporting' : 'accountDeleting')}</p>}
      {accountError && <p className="account-error" role="alert">{accountError}</p>}
    </div>}
    {accountNotice && <p ref={accountNoticeText} className="account-notice" role="status" tabIndex={-1}>{accountNotice}</p>}
  </>;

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
    <AuthPanel onSessionChange={sessionChanged} signInRequest={signInRequest} signedOutRequest={signedOutRequest}
      signedOutHint={t('savedSignInPrompt')} footer={accountData}/>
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
