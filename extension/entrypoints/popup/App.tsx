import { useEffect, useRef, useState } from 'react';
import { browser } from 'wxt/browser';
import { sendToTabInjecting } from '@/lib/inject';
import { formatImageCount, formatNumber, getUiLanguage, t } from '@/lib/i18n';
import { errorMessage, sendToBackground, sendToTab } from '@/lib/messages';
import type { AccountUser, AnalysisResponse, PageData } from '@/lib/types';
import { AnalysisResults, Icon } from './sections';
import { AuthPanel } from './AuthPanel';
import { SaveAnalysisButton } from './SaveAnalysisButton';

// The store listings link to the same page (#111).
const PRIVACY_POLICY_URL = 'https://github.com/Alex-Bancila/ConstantaE/blob/main/docs/privacy-policy.md';

type Mode = 'demo' | 'live';
type ConfirmedPage = { tabId: number; url: string };
type State =
  | { kind: 'idle' }
  | { kind: 'loading'; step: string }
  | { kind: 'not-product'; source: ConfirmedPage }
  | { kind: 'error'; message: string; confirmedPage?: ConfirmedPage }
  | { kind: 'done'; result: AnalysisResponse };

// The demo mode (sample listing, no backend) only exists in `npm run dev`. A production
// build always analyses the current tab; use WXT_USE_MOCK=true to try it without a backend.
const DEMO_AVAILABLE = import.meta.env.DEV;
const POLL_INTERVAL_MS = 1000;
const MAX_POLLS = 60;
const USE_MOCK = import.meta.env.WXT_USE_MOCK === 'true';
const UNSUPPORTED_PAGE_MESSAGE =
  t('errorUnsupportedPage');

export default function App() {
  const [mode, setMode] = useState<Mode>('live');
  const [state, setState] = useState<State>({ kind: 'idle' });
  const [page, setPage] = useState<PageData | null>(null);
  const [user, setUser] = useState<AccountUser | null>();
  const [signInRequest, setSignInRequest] = useState(0);
  const [savedViewError, setSavedViewError] = useState(false);
  const activeAnalysis = useRef<object | null>(null);

  useEffect(() => () => { activeAnalysis.current = null; }, []);
  // Opening the popup analyses the current tab straight away.
  useEffect(() => { void analyze(); }, []);

  async function analyze(confirmedPage?: ConfirmedPage) {
    if (activeAnalysis.current) return;
    const request = {};
    activeAnalysis.current = request;
    const isCurrent = () => activeAnalysis.current === request;
    if (mode === 'live') setPage(null);
    setState({ kind: 'loading', step: mode === 'demo' ? t('loadingSample') : t('extractingListing') });

    try {
      if (DEMO_AVAILABLE && mode === 'demo') {
        const demo = await import('./demo');
        await sleep(900);
        if (!isCurrent()) return;
        setPage(demo.demoPage);
        setState({ kind: 'done', result: demo.demoAnalysis() });
        return;
      }

      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      if (!isCurrent()) return;
      if (tab?.id == null) throw new Error(t('errorNoActiveTab'));
      const tabId = tab.id;
      if (isRestrictedPage(tab.url)) throw new Error(t('errorInaccessiblePage'));

      let extracted: PageData;
      try {
        extracted = await sendToTabInjecting<PageData>(tabId, { type: 'EXTRACT_PAGE' });
      } catch {
        throw new Error(UNSUPPORTED_PAGE_MESSAGE);
      }
      if (!isCurrent()) return;
      validatePage(extracted);
      setPage(extracted);
      const confirmed = confirmedPage?.tabId === tabId && confirmedPage.url === extracted.url;
      if (!looksLikeProduct(extracted) && !confirmed) {
        setState({ kind: 'not-product', source: { tabId, url: extracted.url } });
        return;
      }
      setState({ kind: 'loading', step: t('sendingData') });

      let result = await sendToBackground<AnalysisResponse>({
        type: 'ANALYZE', page: { ...extracted, language: getUiLanguage() },
      });
      if (!isCurrent()) return;
      validateAnalysis(result);
      for (let polls = 0; result.status === 'pending' && polls < MAX_POLLS; polls++) {
        setState({ kind: 'loading', step: t('analysisQueued', [String(polls + 1), String(MAX_POLLS)]) });
        await sleep(POLL_INTERVAL_MS);
        if (!isCurrent()) return;
        result = await sendToBackground<AnalysisResponse>({
          type: 'GET_ANALYSIS',
          analysisId: result.analysisId,
        });
        if (!isCurrent()) return;
        validateAnalysis(result);
      }
      if (result.status === 'pending') throw new Error(t('errorAnalysisTimeout'));
      if (result.status === 'failed') throw new Error(t('errorAnalysisFailed'));

      setState({ kind: 'done', result });
      // Badge delivery remains best-effort and targets the tab that was extracted.
      await sendToTab(tabId, { type: 'SHOW_BADGES', images: result.images }).catch(() => undefined);
    } catch (error: unknown) {
      if (!isCurrent()) return;
      setState({ kind: 'error', message: errorMessage(error), confirmedPage });
    } finally {
      if (isCurrent()) activeAnalysis.current = null;
    }
  }

  function changeMode(nextMode: Mode) {
    // Invalidate every awaited stage of the previous request, including polling.
    activeAnalysis.current = null;
    setMode(nextMode);
    setState({ kind: 'idle' });
    setPage(null);
  }

  return (
    <div className="popup-shell">
      <header className="popup-header flex items-center justify-between gap-3">
        <div className="brand flex items-center gap-2"><span className="brand-mark"><Icon name="scan" size={18}/></span><h1>ConstantaE</h1></div>
        <span className="header-caption">{t('productReview')}</span>
      </header>
      <AuthPanel compact onSessionChange={setUser} signInRequest={signInRequest}>
        <button type="button" className="saved-pages-button" onClick={() => {
          setSavedViewError(false);
          void browser.runtime.openOptionsPage().catch(() => setSavedViewError(true));
        }}>{t('savedPagesTitle')}</button>
        {savedViewError && <p role="alert" className="account-error">{t('savedOpenFailed')}</p>}
      </AuthPanel>
      <main className="popup-main">
        <div className="listing-toolbar flex items-center justify-between gap-3">
          <p className="listing-source">{page ? page.site?.toUpperCase() || t('unknownSite') : t('currentTab')}{mode === 'demo' && <span>{t('demoListing')}</span>}</p>
          {DEMO_AVAILABLE && <select className="mode-selector" aria-label={t('analysisMode')} value={mode} onChange={(event) => changeMode(event.currentTarget.value as Mode)}>
            <option value="demo">{t('modeDemo')}</option>
            <option value="live">{t('modeLive')}</option>
          </select>}
        </div>
        {page && <ProductHeader page={page}/>}
        {state.kind !== 'loading' && state.kind !== 'error' && state.kind !== 'not-product' && <button type="button" className="button button-primary" onClick={() => void analyze()}><Icon name={state.kind === 'done' ? 'refresh' : 'scan'} size={16}/><span>{state.kind === 'done' ? t('analyzeAgain') : mode === 'demo' ? t('runDemoAnalysis') : t('analyzeCurrentPage')}</span></button>}
        <p className="mode-description">{mode === 'demo' ? t('demoDescription') : USE_MOCK ? t('liveMockDescription') : t('liveDescription')}</p>
        {state.kind === 'idle' && <section className="idle-state" aria-label={t('readyToAnalyze')}><h2>{t('readyToAnalyze')}</h2><p>{t('readyDescription')}</p></section>}
        {state.kind === 'loading' && <section className="loading-state flex items-start gap-3" role="status"><span className="loading-icon shrink-0 motion-safe:animate-spin"><Icon name="loader" size={18}/></span><div className="min-w-0"><h2 className="state-title">{t('analyzingProduct')}</h2><p className="state-detail">{state.step}</p></div></section>}
        {state.kind === 'not-product' && <section className="non-product-state" aria-labelledby="non-product-heading">
          <h2 id="non-product-heading" className="state-title">{t('nonProductPage')}</h2>
          <p className="state-detail">{t('nonProductDescription')}</p>
          <button type="button" className="button button-primary retry-button" onClick={() => void analyze(state.source)}>{t('analyzeAnyway')}</button>
        </section>}
        {state.kind === 'error' && <section className="error-state" role="alert"><div className="error-heading flex items-center gap-2"><Icon name="warning" size={16}/><h2 className="state-title">{t('analysisUnavailable')}</h2></div><p className="error-detail">{state.message}</p><button type="button" onClick={() => void analyze(state.confirmedPage)} className="button button-primary retry-button">{t('tryAgain')}</button></section>}
        {state.kind === 'done' && <>
          <AnalysisResults analysis={state.result}/>
          <SaveAnalysisButton key={`${state.result.analysisId}:${user?.id ?? 'guest'}`} analysisId={state.result.analysisId}
            user={user} mock={mode === 'demo' || USE_MOCK} onSignIn={() => setSignInRequest((value) => value + 1)}/>
        </>}
        <footer className="popup-footer">
          <p>{t('legalDisclaimer')}</p>
          <a className="footer-link" href={PRIVACY_POLICY_URL} target="_blank" rel="noopener noreferrer">{t('privacyPolicy')}</a>
        </footer>
      </main>
    </div>
  );
}

function ProductHeader({ page }: { page: PageData }) {
  const price = page.price == null ? t('priceUnavailable') : [formatNumber(page.price), page.currency].filter(Boolean).join(' ');
  const imageCount = page.images.filter((image) => image.trim()).length;
  const fields = [
    { label: t('fieldTitle'), found: Boolean(page.title?.trim()) },
    { label: t('fieldPrice'), found: page.price !== null },
    { label: t('tabSeller'), found: Boolean(page.seller.name?.trim() || page.seller.cui?.trim()) },
    { label: t('tabImages'), found: imageCount > 0, detail: imageCount ? formatImageCount(imageCount) : undefined },
  ];
  return (
    <section className="product-summary" aria-label={t('currentListing')}>
      <h2>{page.title?.trim() ? page.title : t('untitledListing')}</h2>
      <div className="product-details flex items-baseline justify-between gap-2">
        <span className="product-price">{price}</span>
        <p className="product-seller">{page.seller.name?.trim() ? page.seller.name : page.seller.cui?.trim() ? page.seller.cui : t('sellerUnknown')}</p>
      </div>
      {fields.some((field) => !field.found) && <div className="partial-product-data">
        <h3>{t('partialProductData')}</h3>
        <dl className="extracted-fields" aria-label={t('extractedFields')}>
          {fields.map((field) => <div key={field.label}>
            <dt>{field.label}</dt>
            <dd className={field.found ? 'field-found' : 'muted'}>{field.detail ?? t(field.found ? 'fieldFound' : 'fieldMissing')}</dd>
          </div>)}
        </dl>
      </div>}
    </section>
  );
}

// PageData currently has no product indicator. Keep this fallback in one place
// so #94 can supply an explicit signal later. Page titles and large images alone
// can also come from articles or homepages, so they require user confirmation.
function looksLikeProduct(page: PageData): boolean {
  return page.price !== null || Boolean(page.title?.trim()
    && page.seller.name?.trim()
    && page.images.some((image) => image.trim()));
}

function isRestrictedPage(url: string | undefined): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return !['http:', 'https:'].includes(parsed.protocol)
      || parsed.hostname === 'chromewebstore.google.com'
      || (parsed.hostname === 'chrome.google.com' && /^\/webstore(?:\/|$)/.test(parsed.pathname));
  } catch {
    return true;
  }
}

function validatePage(page: PageData): void {
  if (!page || typeof page.url !== 'string' || !page.url.trim()
    || !page.seller || !page.legalLinks
    || ![page.site, page.title, page.currency, page.seller.name, page.seller.cui].every((value) => value === null || typeof value === 'string')
    || ![null, 'shop', 'business', 'private'].includes(page.sellerType)
    || (page.price !== null && !Number.isFinite(page.price))
    || !Array.isArray(page.images) || page.images.some((image) => typeof image !== 'string')
    || typeof page.legalLinks.anpc !== 'boolean' || typeof page.legalLinks.sol !== 'boolean'
    || typeof page.hasReturnPolicy !== 'boolean') {
    throw new Error(UNSUPPORTED_PAGE_MESSAGE);
  }
}

function validateAnalysis(data: AnalysisResponse): void {
  if (!data || typeof data.analysisId !== 'string' || !data.analysisId.trim()
    || !['pending', 'done', 'failed'].includes(data.status)
    || !Array.isArray(data.images) || data.images.some((image) => (
      !image || typeof image.url !== 'string' || !Number.isFinite(image.aiProbability)
      || !Array.isArray(image.signals) || image.signals.some((signal) => typeof signal !== 'string')
    ))
    || (data.trust !== null && (!data.trust || (data.trust.score !== null && !Number.isFinite(data.trust.score)) || !Array.isArray(data.trust.checks) || !Array.isArray(data.trust.notices)
      || data.trust.notices.some((notice) => typeof notice !== 'string')
      || data.trust.checks.some((check) => (
        !check || typeof check.id !== 'string' || typeof check.passed !== 'boolean' || typeof check.message !== 'string'
      ))))
    || (data.legal !== null && (!data.legal || typeof data.legal.summary !== 'string' || !Array.isArray(data.legal.citations)
      || data.legal.citations.some((citation) => (
        !citation || typeof citation.law !== 'string' || typeof citation.article !== 'string' || typeof citation.text !== 'string'
      ))))) {
    throw new Error(t('errorInvalidAnalysis'));
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
