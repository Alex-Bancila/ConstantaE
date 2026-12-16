import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { formatImageCount, formatNumber, t } from '@/lib/i18n';
import { legalReportAdapter } from '@/lib/legal-contract';
import { appliesToSeller, legalSourceUrl, normalizeLegalView, type CitedClaim, type LegalView } from '@/lib/legal-view';
import { aiRisk, percent } from '@/lib/risk';
import { formatSignals } from '@/lib/signals';
import type { AnalysisResponse, Citation, ImageResult, LegalReport, TrustReport } from '@/lib/types';

type IconName = 'shield' | 'image' | 'check' | 'warning' | 'scale' | 'arrow' | 'refresh' | 'loader' | 'scan';

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    shield: <><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/></>,
    image: <><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></>,
    check: <><path d="m5 12 4 4L19 6"/></>,
    warning: <><path d="m10.3 3.8-8.1 14A2 2 0 0 0 3.9 21h16.2a2 2 0 0 0 1.7-3.2l-8.1-14a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></>,
    scale: <><path d="M12 3v18M5 7h14M5 7l-3 6a4 4 0 0 0 6 0L5 7Zm14 0-3 6a4 4 0 0 0 6 0l-3-6ZM7 21h10"/></>,
    arrow: <><path d="M15 3h6v6M10 14 21 3"/><path d="M21 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h6"/></>,
    refresh: <><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5 9a8 8 0 0 1 14-2l1 5M4 12l1 5a8 8 0 0 0 14-2"/></>,
    loader: <><path d="M12 2a10 10 0 0 1 10 10"/></>,
    scan: <><path d="M7 3H5a2 2 0 0 0-2 2v2m14-4h2a2 2 0 0 1 2 2v2M3 17v2a2 2 0 0 0 2 2h2m10 0h2a2 2 0 0 0 2-2v-2"/><circle cx="12" cy="12" r="3"/></>,
  };
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}

function scoreColor(score: number) {
  if (score < 50) return 'score-low';
  if (score < 75) return 'score-caution';
  return 'score-good';
}

function citationUrl(link: unknown): string | null {
  return legalSourceUrl(link);
}

export function ImagesSection({ images, photoSummary }: { images: ImageResult[]; photoSummary?: string | null }) {
  return (
    <section className="report-section" aria-labelledby="image-heading">
      <div className="section-heading flex items-baseline justify-between gap-3">
        <h3 className="section-title" id="image-heading">{t('imageAnalysis')}</h3>
        <span className="section-count">{formatImageCount(images.length)}</span>
      </div>
      {typeof photoSummary === 'string' && photoSummary.trim() && <div className="photo-summary">
        <h4>{t('photoSummary')}</h4>
        <p>{photoSummary}</p>
      </div>}
      {!images.length ? (
        <p className="muted">{t('noImages')}</p>
      ) : (
        <div className="space-y-3">
          {images.map((item, index) => {
            const probability = Math.max(0, Math.min(1, item.aiProbability));
            const risk = aiRisk(probability);
            const estimate = percent(probability);
            return (
              <div className="image-row flex items-start gap-3" key={`${item.url}-${index}`}>
                <div className="image-thumbnail relative flex shrink-0 items-center justify-center overflow-hidden">
                  <Icon name="image" size={20}/>
                  {item.url && <img className="absolute inset-0 h-full w-full object-cover" src={item.url} alt={t('productImage', formatNumber(index + 1))} loading="lazy" onError={(event) => { event.currentTarget.style.display = 'none'; }}/>}</div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-2">
                    <p className="image-label">{t('productImage', formatNumber(index + 1))}</p>
                    <p className={`image-probability ${risk === 'high' ? 'score-low' : risk === 'medium' ? 'score-caution' : 'muted'}`}>{estimate}</p>
                  </div>
                  <p className="image-description">{t('aiLikelihood')}</p>
                  <div className="probability-track" aria-hidden="true"><div className={`probability-fill probability-${risk}`} style={{ width: estimate }}/></div>
                  {item.signals.length > 0 && <p className="image-signals">{formatSignals(item.signals)}</p>}
                </div>
              </div>
            );
          })}
        </div>
      )}
      <p className="section-note">{t('aiDisclaimer')}</p>
    </section>
  );
}

export function TrustSection({ trust }: { trust: TrustReport | null }) {
  return (
    <section className="report-section" aria-labelledby="trust-heading">
      <div className="section-heading flex items-baseline justify-between gap-3">
        <h3 className="section-title" id="trust-heading">{t('sellerTrustCheck')}</h3>
        {trust?.score !== null && trust && <span className={`trust-score ${scoreColor(trust.score)}`}>{formatNumber(trust.score)}/100</span>}
      </div>
      {!trust ? <p className="muted">{t('noTrustAssessment')}</p> : (
        <>
          <p className="trust-description">{t('trustDisclaimer')}</p>
          {trust.score === null && <p className="muted">{t('trustScoreInsufficientChecks')}</p>}
          {trust.notices.map((notice, index) => <p className="muted" key={`notice-${index}`}>{notice}</p>)}
          <div className="space-y-3">
            {trust.checks.length === 0 ? <p className="muted">{t('noTrustChecks')}</p> : trust.checks.map((check) => (
              <div key={check.id} className="flex items-start gap-2">
                <span className={`trust-check-icon shrink-0 ${check.passed ? 'score-good' : 'score-caution'}`}><Icon name={check.passed ? 'check' : 'warning'} size={16}/></span>
                <p><span className="sr-only">{check.passed ? t('passedPrefix') : t('needsReviewPrefix')}</span>{check.message}</p>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}

export function LegalSection({ legal, trust }: { legal: LegalReport | null; trust?: TrustReport | null }) {
  let details: LegalView | null = null;
  let invalidDetails = false;
  if (legal) {
    try {
      // null: a report from before #99/#100, which only has {summary, citations}.
      const decoded = legalReportAdapter.decode(legal);
      if (decoded !== null) { details = normalizeLegalView(decoded); invalidDetails = details === null; }
    } catch { invalidDetails = true; }
  }
  const legacy = legal && typeof legal.summary === 'string' && Array.isArray(legal.citations);
  return (
    <section className="report-section" aria-labelledby="legal-heading">
      <h3 className="section-title" id="legal-heading">{t('legalReport')}</h3>
      {details ? <StructuredLegalReport details={details} trust={trust}/> : !legacy ? <p className="muted">{t('noLegalReport')}</p> : (
        // A report from before #99/#100 is shown exactly as sent, with no notes about the parts
        // it doesn't have. A structured report that fails validation adds the incomplete note.
        <>
          <p>{legal.summary}</p>
          <LegalCitations citations={legal.citations} descriptiveLabels={false}/>
          {invalidDetails && <p className="legal-note">{t('legalIncomplete')}</p>}
        </>
      )}
    </section>
  );
}

function LegalCitations({ citations, descriptiveLabels = true }: { citations: Citation[]; descriptiveLabels?: boolean }) {
  const readable = citations.filter((citation) => citation && typeof citation.law === 'string'
    && typeof citation.article === 'string' && typeof citation.text === 'string');
  return <div className="citations space-y-4">
    {!readable.length ? <p className="muted">{t('noCitations')}</p> : readable.map((citation, index) => {
      const link = citationUrl(citation.link);
      return <div key={`${citation.law}-${citation.article}-${index}`} className="citation">
        <p className="citation-heading">{citation.law}{' '}<span className="citation-article">{citation.article}</span></p>
        <p className="citation-text">{citation.text}</p>
        {link && <a className="citation-link inline-flex items-center gap-2" href={link} target="_blank" rel="noopener noreferrer"
          aria-label={descriptiveLabels ? t('legalCitationLabel', [citation.law, citation.article]) : undefined}>{t('openLegislation')} <Icon name="arrow" size={14}/></a>}
      </div>;
    })}
  </div>;
}

function LegalClaim({ claim }: { claim: CitedClaim }) {
  return <article className="legal-claim"><p>{claim.text}</p><LegalCitations citations={claim.citations}/></article>;
}

function StructuredLegalReport({ details, trust }: { details: LegalView; trust?: TrustReport | null }) {
  const topics = [
    { id: 'withdrawal', label: t('legalWithdrawal') },
    { id: 'guarantee', label: t('legalGuarantee') },
    { id: 'complaints', label: t('legalComplaints') },
  ] as const;
  const failedChecks = new Set((Array.isArray(trust?.checks) ? trust.checks : []).filter((check) => check.passed === false).map((check) => check.id));
  const warnings = details.warnings.filter((warning) => appliesToSeller(warning, details.sellerKind) && failedChecks.has(warning.checkId));
  return <div className="legal-details">
    {details.sellerKind === 'private' && <p className="legal-context" role="note">{t('legalPrivateSeller')}</p>}
    {details.sellerKind === 'unknown' && <p className="legal-context" role="note">{t('legalSellerUnknown')}</p>}
    {details.incomplete && <p className="legal-note" role="status">{t('legalIncomplete')}</p>}
    <section className="legal-rights" aria-labelledby="legal-rights-heading">
      <h4 id="legal-rights-heading">{t('legalRightsTitle')}</h4>
      {topics.map((topic) => {
        const claims = details.rights[topic.id].filter((claim) => appliesToSeller(claim, details.sellerKind));
        return <section className="legal-topic" key={topic.id} aria-labelledby={`legal-${topic.id}-heading`}>
          <h5 id={`legal-${topic.id}-heading`}>{topic.label}</h5>
          {!claims.length ? <p className="muted">{t('legalNoCitedAssessment')}</p>
            : claims.map((claim, index) => <LegalClaim key={index} claim={claim}/>)}
        </section>;
      })}
    </section>
    <section className="legal-warnings" aria-labelledby="legal-warnings-heading">
      <h4 id="legal-warnings-heading">{t('legalWarningsTitle')}</h4>
      {!warnings.length ? <p className="muted">{t('legalNoCitedWarnings')}</p>
        : warnings.map((warning, index) => <LegalClaim key={index} claim={warning}/>)}
    </section>
    <TermsAssessment terms={details.terms} sellerKind={details.sellerKind}/>
  </div>;
}

function TermsAssessment({ terms, sellerKind }: { terms: LegalView['terms']; sellerKind: LegalView['sellerKind'] }) {
  const clauses = terms.clauses.filter((clause) => appliesToSeller(clause, sellerKind));
  const incomplete = terms.incomplete || (terms.clauses.length > 0 && clauses.length === 0);
  const state = terms.status === 'unreadable' ? 'legalTermsUnreadable' : terms.status === 'check-unavailable' ? 'legalCheckUnavailable'
    : terms.status !== 'checked' ? 'legalTermsUnknown' : incomplete ? 'legalTermsIncomplete'
      : clauses.length ? 'legalFlaggedIntro' : 'legalNoFlaggedClauses';
  return <section className="legal-terms" aria-labelledby="legal-terms-heading">
    <h4 id="legal-terms-heading">{t('legalTermsTitle')}</h4>
    <p className="legal-note" role="status">{t(state)}</p>
    {terms.status === 'checked' && clauses.map((clause, index) => <article className="legal-flag" key={index}>
      <p className="legal-quote-label">{t('legalQuotedClause')}</p>
      <blockquote className="legal-clause-quote"><p>{clause.quote}</p></blockquote>
      <p className="legal-explanation">{clause.explanation}</p>
      <LegalCitations citations={clause.citations}/>
    </article>)}
  </section>;
}

const resultTabs = [
  { id: 'images', label: t('tabImages') },
  { id: 'seller', label: t('tabSeller') },
  { id: 'legal', label: t('tabLegal') },
] as const;

export function AnalysisResults({ analysis }: { analysis: AnalysisResponse }) {
  const [activeTab, setActiveTab] = useState<typeof resultTabs[number]['id']>('images');
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const images = analysis.images ?? [];
  const isEmpty = images.length === 0 && analysis.trust === null && analysis.legal === null;
  const highestProbability = images.length ? images.reduce((highest, image) => (
    Math.max(highest, Math.round(Math.max(0, Math.min(1, image.aiProbability)) * 100))
  ), 0) : null;

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    let next: number;
    switch (event.key) {
      case 'ArrowRight': next = (index + 1) % resultTabs.length; break;
      case 'ArrowLeft': next = (index + resultTabs.length - 1) % resultTabs.length; break;
      case 'Home': next = 0; break;
      case 'End': next = resultTabs.length - 1; break;
      default: return;
    }
    const nextTab = resultTabs[next];
    if (!nextTab) return;
    event.preventDefault();
    setActiveTab(nextTab.id);
    tabRefs.current[next]?.focus();
  }

  return (
    <section className="analysis-results" aria-labelledby="overview-heading">
      <div className="overview-heading flex items-center justify-between gap-3">
        <h2 id="overview-heading">{t('analysisOverview')}</h2>
        <p className={`${isEmpty ? 'muted' : 'completion-status'} flex items-center gap-1`} role="status">{!isEmpty && <Icon name="check" size={14}/>}{t(isEmpty ? 'noAnalysisResults' : 'complete')}</p>
      </div>
      <dl className="overview-metrics grid grid-cols-3 gap-3">
        <div><dt>{t('highestAiEstimate')}</dt><dd>{highestProbability == null ? t('notAvailable') : `${formatNumber(highestProbability)}%`}</dd></div>
        <div><dt>{t('sellerScore')}</dt><dd>{analysis.trust?.score != null ? `${formatNumber(analysis.trust.score)}/100` : t('notAvailable')}</dd></div>
        <div><dt>{t('legalSources')}</dt><dd>{analysis.legal ? formatNumber(analysis.legal.citations.length) : t('notAvailable')}</dd></div>
      </dl>
      <div className="results-tabs grid grid-cols-3 gap-1" role="tablist" aria-label={t('analysisResults')}>
        {resultTabs.map((tab, index) => (
          <button
            key={tab.id}
            ref={(element) => { tabRefs.current[index] = element; }}
            type="button"
            role="tab"
            id={`result-tab-${tab.id}`}
            aria-controls={`result-panel-${tab.id}`}
            aria-selected={activeTab === tab.id}
            tabIndex={activeTab === tab.id ? 0 : -1}
            className="result-tab"
            onClick={() => setActiveTab(tab.id)}
            onKeyDown={(event) => navigateTabs(event, index)}
          >{tab.label}</button>
        ))}
      </div>
      <div className="result-panel" role="tabpanel" id="result-panel-images" aria-labelledby="result-tab-images" tabIndex={0} hidden={activeTab !== 'images'}>
        <ImagesSection images={analysis.images} photoSummary={analysis.photoSummary}/>
      </div>
      <div className="result-panel" role="tabpanel" id="result-panel-seller" aria-labelledby="result-tab-seller" tabIndex={0} hidden={activeTab !== 'seller'}>
        <TrustSection trust={analysis.trust}/>
      </div>
      <div className="result-panel" role="tabpanel" id="result-panel-legal" aria-labelledby="result-tab-legal" tabIndex={0} hidden={activeTab !== 'legal'}>
        <LegalSection legal={analysis.legal} trust={analysis.trust}/>
      </div>
    </section>
  );
}
