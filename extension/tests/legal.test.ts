import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import * as ts from 'typescript';
import React, { act } from 'react';
import { JSDOM } from 'jsdom';
import type { CitedClaim } from '../lib/legal-view';
import type { Citation, LegalReport, TrustReport } from '../lib/types';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const json = (file: string) => JSON.parse(readFileSync(path.resolve(root, file), 'utf8'));
const analysis = () => json('../shared/mock-analysis.json');
// A report from before #99/#100: only the summary and its citations.
const legacyLegal = () => { const { summary, citations } = analysis().legal; return { summary, citations }; };
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
// Compare page elements with assert.ok(a === b), never assert.equal(element, ...): when that
// fails, Node prints the element with React's whole component tree, which can use many GB.

// Explicit UI fixtures, NOT backend response examples or real legal advice.
const citation = (): Citation => ({ law: 'OUG 34/2014', article: 'Art. 9',
  text: '[TEST] Retrieved article text supplied by the backend.',
  link: 'https://legislatie.just.ro/Public/DetaliiDocumentAfis/269119' });
const claim = (text: string, appliesTo: CitedClaim['appliesTo'] = 'trader'): CitedClaim => ({ text, appliesTo, citations: [citation()] });
const clause = (quote = '  [TEST] Original clause\nfrom the shop.  ') => ({ quote,
  explanation: '[TEST] Plain-language explanation from the backend.', appliesTo: 'trader', citations: [citation()] });
const view = (): any => ({ sellerKind: 'trader', rights: {
  withdrawal: [claim('[TEST] Backend withdrawal assessment.')],
  guarantee: [claim('[TEST] Backend guarantee assessment.')],
  complaints: [claim('[TEST] Backend assessment of ANPC, SAL and applicable complaint channels.')],
}, warnings: [{ ...claim('[TEST] Backend explanation of a failed seller check.'), checkId: 'anpc_link' }],
terms: { status: 'checked', clauses: [] } });

interface Settings {
  language?: string;
  view?: unknown;
  adapterThrows?: boolean;
  legal?: LegalReport | null;
  trust?: TrustReport | null;
  app?: boolean;
}

function harness(settings: Settings = {}) {
  const language = settings.language ?? 'en-GB';
  const catalog = json(`public/_locales/${language.startsWith('en') ? 'en' : 'ro'}/messages.json`);
  const messages: Array<{ type: string }> = [];
  function text(key: string, substitutions?: string | string[]) {
    const item = catalog[key];
    assert.ok(item, 'Missing translation: ' + key);
    const values = Array.isArray(substitutions) ? substitutions : [substitutions];
    return item.message.replace(/\$([a-z_]+)\$/gi, (_: string, name: string) =>
      item.placeholders[name.toLowerCase()].content.replace(/\$(\d)/g,
        (_: string, index: string) => values[Number(index) - 1] ?? ''));
  }
  const browser = {
    i18n: { getUILanguage: () => language, getMessage: text },
    tabs: { query: async () => [{ id: 1, url: json('../shared/example-page.json').url }],
      sendMessage: async (_id: number, message: { type: string }) => {
        messages.push(message);
        return { ok: true, data: message.type === 'EXTRACT_PAGE' ? json('../shared/example-page.json') : undefined };
      } },
    scripting: { executeScript: async () => [] },
    runtime: { sendMessage: async (message: { type: string }) => {
      messages.push(message);
      return { ok: true, data: { ...analysis(), legal: Object.hasOwn(settings, 'legal') ? settings.legal : analysis().legal,
        trust: Object.hasOwn(settings, 'trust') ? settings.trust : analysis().trust } };
    },
    // The account box listens for session changes once #123 (saved pages) lands.
    onMessage: { addListener() {}, removeListener() {} } },
  };
  const cache = new Map<string, { exports: any }>();
  function load(file: string): any {
    const full = path.resolve(root, file);
    if (cache.has(full)) return cache.get(full)!.exports;
    if (full.endsWith('.json')) return JSON.parse(readFileSync(full, 'utf8'));
    if (full.endsWith('legal-contract.ts') && (Object.hasOwn(settings, 'view') || settings.adapterThrows)) {
      return { legalReportAdapter: { decode: () => {
        if (settings.adapterThrows) throw new Error('private adapter diagnostic');
        return settings.view;
      } } };
    }
    const mod = { exports: {} };
    cache.set(full, mod);
    const source = readFileSync(full, 'utf8').replaceAll('import.meta.env.DEV', 'false')
      .replaceAll('import.meta.env.WXT_USE_MOCK', '"false"');
    const code = ts.transpileModule(source, { fileName: full, compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
    } }).outputText;
    const localRequire = (id: string): any => {
      if (id === 'wxt/browser') return { browser };
      if (!id.startsWith('.') && !id.startsWith('@/')) return require(id);
      let next = id.startsWith('@/') ? path.resolve(root, id.slice(2)) : path.resolve(path.dirname(full), id);
      if (!path.extname(next)) next += existsSync(next + '.tsx') ? '.tsx' : '.ts';
      return load(next);
    };
    vm.runInNewContext(code, { module: mod, exports: mod.exports, require: localRequire, URL, Error, setTimeout, clearTimeout,
      fetch: () => { throw new Error('The legal UI must not fetch or generate analysis.'); } }, { filename: full });
    return mod.exports;
  }
  return { settings, messages, load, text };
}

async function mount(h: ReturnType<typeof harness>) {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>');
  const values = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const previous = Object.fromEntries(Object.keys(values).map((key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  for (const [key, value] of Object.entries(values)) Object.defineProperty(globalThis, key, { configurable: true, value, writable: true });
  const { createRoot } = await import('react-dom/client');
  const sections = h.load('entrypoints/popup/sections.tsx');
  const component = h.settings.app ? h.load('entrypoints/popup/App.tsx').default : sections.LegalSection;
  const props = h.settings.app ? {} : { legal: Object.hasOwn(h.settings, 'legal') ? h.settings.legal : analysis().legal,
    trust: Object.hasOwn(h.settings, 'trust') ? h.settings.trust : analysis().trust };
  const reactRoot = createRoot(dom.window.document.getElementById('root')!);
  await act(async () => { reactRoot.render(React.createElement(React.StrictMode, null, React.createElement(component, props))); await tick(); });
  return { doc: dom.window.document,
    async close() {
      await act(async () => reactRoot.unmount()); dom.window.close();
      for (const key of Object.keys(values)) {
        if (previous[key]) Object.defineProperty(globalThis, key, previous[key]!);
        else Reflect.deleteProperty(globalThis, key);
      }
    },
  };
}

test('rights topics, failed-check warnings and each associated law/article are rendered separately', async () => {
  const data = view();
  const h = harness({ view: data });
  const ui = await mount(h);
  try {
    assert.deepEqual([...ui.doc.querySelectorAll('.legal-topic h5')].map((item) => item.textContent),
      ['Right of withdrawal', 'Legal guarantee', 'Complaints and dispute resolution']);
    for (const [topic, claims] of Object.entries(data.rights) as Array<[string, CitedClaim[]]>) {
      const section = ui.doc.querySelector(`#legal-${topic}-heading`)!.parentElement!;
      assert.ok(section.textContent!.includes(claims[0]!.text));
      assert.ok(section.textContent!.includes(citation().law));
      assert.ok(section.textContent!.includes(citation().article));
      const link = section.querySelector('a')!;
      assert.equal(link.href, citation().link);
      assert.equal(link.target, '_blank');
      assert.equal(link.rel, 'noopener noreferrer');
      assert.equal(link.getAttribute('aria-label'), h.text('legalCitationLabel', [citation().law, citation().article]));
    }
    assert.ok(ui.doc.querySelector('.legal-warnings')!.textContent!.includes(data.warnings[0].text));
    assert.equal(ui.doc.querySelector('.legal-rights')!.contains(ui.doc.querySelector('.legal-warnings')), false);
  } finally { await ui.close(); }
});

for (const [url, allowed] of [
  ['https://legislatie.just.ro/Public/DetaliiDocumentAfis/269119', true],
  ['https://legislatie.just.ro/Public/DetaliiDocument/269119#id_artA9', true],
  ['https://legislatie.just.ro/', true], ['https://legislatie.just.ro:443/', true],
  ['http://legislatie.just.ro/', false], ['javascript:alert(1)', false], ['data:text/html,test', false],
  ['https://example.test/', false], ['https://legislatie.just.ro.evil.test/', false],
  ['https://legislatie.just.ro@evil.test/', false], ['https://user:password@legislatie.just.ro/', false],
  ['https://legislatie.just.ro:8443/', false], ['https://www.legislatie.just.ro/', false],
  ['//legislatie.just.ro/', false], ['', false], [null, false], [42, false], [{}, false],
] as const) {
  test(`official legislation URL validation: ${typeof url === 'string' ? url : JSON.stringify(url)}`, () => {
    const validate = harness().load('lib/legal-view.ts').legalSourceUrl;
    assert.equal(validate(url) !== null, allowed);
  });
}

test('uncited or partly unsupported claims are omitted even when legacy global citations exist', async () => {
  const data = view();
  data.rights.withdrawal = [{ ...claim('UNSUPPORTED CLAIM'), citations: [] }];
  data.rights.guarantee = [{ ...claim('PARTLY UNSUPPORTED CLAIM'), citations: [citation(), { ...citation(), link: 'https://example.test/' }] }];
  const h = harness({ view: data });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.body.textContent!.includes('UNSUPPORTED CLAIM'), false);
    assert.equal(ui.doc.querySelectorAll('.legal-topic .legal-claim').length, 1);
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalIncomplete')));
  } finally { await ui.close(); }
});

test('only warnings attached to actual failed checks can be shown', async () => {
  // Spread the shared mock so fields added to TrustReport later (e.g. notices, #80) stay present.
  for (const trust of [null, { ...analysis().trust, score: 100, checks: [{ id: 'anpc_link', passed: true, message: 'Backend check passed.' }] }]) {
    const h = harness({ view: view(), trust });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.querySelector('.legal-warnings .legal-claim') === null, '.legal-warnings .legal-claim should not be shown');
      assert.ok(ui.doc.querySelector('.legal-warnings')!.textContent!.includes(h.text('legalNoCitedWarnings')));
    } finally { await ui.close(); }
  }
});

test('multiple flags preserve original quotations and backend explanations with their citations', async () => {
  const data = view();
  data.terms = { status: 'checked', clauses: [clause(), { ...clause('[TEST] Second clause.'),
    explanation: '[TEST] Second backend explanation.', citations: [{ ...citation(), article: 'Art. 6' }] }] };
  const h = harness({ view: data });
  const ui = await mount(h);
  try {
    const flags = [...ui.doc.querySelectorAll('.legal-flag')];
    assert.equal(flags.length, 2);
    flags.forEach((flag, index) => {
      assert.equal(flag.querySelector('blockquote')!.textContent, data.terms.clauses[index].quote);
      assert.equal(flag.querySelector('.legal-explanation')!.textContent, data.terms.clauses[index].explanation);
      assert.ok(flag.textContent!.includes(data.terms.clauses[index].citations[0].article));
      assert.equal(flag.querySelectorAll('a').length, 1);
    });
    assert.ok(ui.doc.querySelector('.legal-terms')!.textContent!.includes(h.text('legalFlaggedIntro')));
  } finally { await ui.close(); }
});

for (const bad of [
  { citations: [] }, { citations: [{ ...citation(), link: 'http://legislatie.just.ro/' }] },
  { citations: [{ ...citation(), article: '' }] }, { quote: ' ' }, { explanation: null }, { appliesTo: undefined },
]) {
  test(`a malformed/uncited flag is withheld: ${Object.keys(bad).join(',')}`, async () => {
    const data = view();
    data.terms = { status: 'checked', clauses: [{ ...clause('UNSUPPORTED QUOTATION'), ...bad }] };
    const h = harness({ view: data });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.querySelector('.legal-flag') === null, '.legal-flag should not be shown');
      assert.equal(ui.doc.body.textContent!.includes('UNSUPPORTED QUOTATION'), false);
      assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
      assert.ok(ui.doc.body.textContent!.includes(h.text('legalTermsIncomplete')));
    } finally { await ui.close(); }
  });
}

for (const [status, message] of [
  ['unknown', 'legalTermsUnknown'], ['unreadable', 'legalTermsUnreadable'], ['check-unavailable', 'legalCheckUnavailable'],
] as const) {
  test(`terms state ${status} is distinct and never reported as a successful clean check`, async () => {
    const data = view(); data.terms = { status, clauses: [clause()] };
    const h = harness({ view: data });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.querySelector('.legal-terms [role="status"]')!.textContent!.includes(h.text(message)));
      assert.ok(ui.doc.querySelector('.legal-flag') === null, '.legal-flag should not be shown');
      assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
    } finally { await ui.close(); }
  });
}

test('a confirmed completed check with an explicit empty array has the no-flags state', async () => {
  const h = harness({ view: view() });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelector('.legal-terms [role="status"]')!.textContent, h.text('legalNoFlaggedClauses'));
    assert.ok(ui.doc.querySelector('.legal-flag') === null, '.legal-flag should not be shown');
  } finally { await ui.close(); }
});

test('partially supported findings retain valid flags and explicitly mark the check incomplete', async () => {
  const data = view();
  data.terms = { status: 'checked', clauses: [clause('[TEST] Supported quotation.'), { ...clause('UNSUPPORTED'), citations: [] }] };
  const h = harness({ view: data }); const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelectorAll('.legal-flag').length, 1);
    assert.equal(ui.doc.querySelector('blockquote')!.textContent, '[TEST] Supported quotation.');
    assert.equal(ui.doc.body.textContent!.includes('UNSUPPORTED'), false);
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalTermsIncomplete')));
    assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
  } finally { await ui.close(); }
});

for (const incomplete of [true, 'invalid']) {
  test(`an explicitly incomplete check is never presented as a clean empty result: ${incomplete}`, async () => {
    const data = view(); data.terms.incomplete = incomplete;
    const h = harness({ view: data }); const ui = await mount(h);
    try {
      assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
      assert.ok(ui.doc.body.textContent!.includes(h.text('legalTermsIncomplete')));
    } finally { await ui.close(); }
  });
}

for (const clauses of [undefined, null, 'invalid', [null]]) {
  test(`missing/malformed checked findings are not a clean result: ${JSON.stringify(clauses)}`, async () => {
    const data = view(); data.terms = { status: 'checked', clauses };
    const h = harness({ view: data }); const ui = await mount(h);
    try { assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false); }
    finally { await ui.close(); }
  });
}

test('private-seller assessments are explicit; trader-specific rights, warnings and flags are excluded', async () => {
  const data = view(); data.sellerKind = 'private';
  data.rights.withdrawal.push(claim('[TEST] Cited assessment for a private purchase.', 'private'));
  data.terms = { status: 'checked', clauses: [clause('[TEST] Trader-only clause.')] };
  const h = harness({ view: data }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalPrivateSeller')));
    assert.ok(ui.doc.body.textContent!.includes('[TEST] Cited assessment for a private purchase.'));
    assert.equal(ui.doc.body.textContent!.includes('[TEST] Backend guarantee assessment.'), false);
    assert.ok(ui.doc.querySelector('.legal-warnings .legal-claim') === null, '.legal-warnings .legal-claim should not be shown');
    assert.ok(ui.doc.querySelector('.legal-flag') === null, '.legal-flag should not be shown');
    assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalTermsIncomplete')));
  } finally { await ui.close(); }
});

test('unknown seller classification does not silently apply trader rights', async () => {
  const data = view(); delete data.sellerKind;
  data.rights.complaints = [claim('[TEST] Backend statement explicitly applicable to all sellers.', 'all')];
  const h = harness({ view: data }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalSellerUnknown')));
    assert.equal(ui.doc.body.textContent!.includes('[TEST] Backend withdrawal assessment.'), false);
    assert.ok(ui.doc.body.textContent!.includes('[TEST] Backend statement explicitly applicable to all sellers.'));
  } finally { await ui.close(); }
});

test('a private-seller clause can be shown when the backend explicitly marks it applicable and cites it', async () => {
  const data = view(); data.sellerKind = 'private';
  data.terms = { status: 'checked', clauses: [{ ...clause('[TEST] Private purchase clause.'), appliesTo: 'private' }] };
  const ui = await mount(harness({ view: data }));
  try {
    assert.equal(ui.doc.querySelectorAll('.legal-flag').length, 1);
    assert.equal(ui.doc.querySelector('blockquote')!.textContent, '[TEST] Private purchase clause.');
    assert.equal(ui.doc.querySelectorAll('.legal-flag a').length, 1);
  } finally { await ui.close(); }
});

test('incomplete optional sections remain unavailable rather than generating claims', async () => {
  const h = harness({ view: { sellerKind: 'trader', rights: { withdrawal: null, guarantee: 42 }, warnings: 'invalid' } });
  const ui = await mount(h);
  try {
    assert.ok(ui.doc.querySelector('.legal-claim') === null, '.legal-claim should not be shown');
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalIncomplete')));
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalTermsUnknown')));
    assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
  } finally { await ui.close(); }
});

test('all supplied text is rendered literally, including quotations, explanations and citation fields', async () => {
  const unsafe = '<img src=x onerror="alert(1)"><script>alert(1)</script> & text';
  const data = view();
  data.rights.withdrawal[0].text = unsafe;
  data.terms = { status: 'checked', clauses: [{ ...clause(`  ${unsafe}\nOriginal spacing. `), explanation: unsafe,
    citations: [{ ...citation(), law: '<b>Law from backend</b>', article: '<i>Article</i>', text: unsafe }] }] };
  const ui = await mount(harness({ view: data }));
  try {
    assert.equal(ui.doc.querySelector('.legal-rights .legal-claim > p')!.textContent, unsafe);
    assert.equal(ui.doc.querySelector('blockquote')!.textContent, data.terms.clauses[0].quote);
    assert.equal(ui.doc.querySelector('.legal-explanation')!.textContent, unsafe);
    assert.equal(ui.doc.querySelector('.legal-flag .citation-text')!.textContent, unsafe);
    assert.ok(ui.doc.querySelector('.legal-details img, .legal-details script, .legal-details b, .legal-details i') === null, '.legal-details img, .legal-details script, .legal-details b, .legal-details i should not be shown');
  } finally { await ui.close(); }
});

for (const language of ['ro-RO', 'en-GB']) {
  test(`legacy citation link names remain the localized visible text: ${language}`, async () => {
    const h = harness({ language, legal: legacyLegal() }); const ui = await mount(h);
    try {
      const links = [...ui.doc.querySelectorAll('.citation-link')];
      assert.equal(links.length, legacyLegal().citations.length);
      for (const link of links) {
        // Native links use their text as the accessible name when no ARIA name overrides it.
        assert.equal(link.getAttribute('aria-label'), null);
        assert.equal(link.getAttribute('aria-labelledby'), null);
        assert.equal(link.textContent!.trim(), language.startsWith('en') ? 'Open legislation' : 'Deschide legislația');
        assert.equal(link.querySelector('svg')!.getAttribute('aria-hidden'), 'true');
      }
    } finally { await ui.close(); }
  });

  test(`structured citation link names retain the law and article: ${language}`, async () => {
    const data = view();
    const flagSource = { ...citation(), law: '[TEST] Clause source', article: 'Art. 6' };
    data.terms = { status: 'checked', clauses: [{ ...clause(), citations: [flagSource] }] };
    const h = harness({ language, view: data }); const ui = await mount(h);
    try {
      const links = [...ui.doc.querySelectorAll('.legal-details .citation-link')];
      const label = (source: Citation) => h.text('legalCitationLabel', [source.law, source.article]);
      assert.deepEqual(links.map((link) => link.getAttribute('aria-label')),
        [label(citation()), label(citation()), label(citation()), label(citation()), label(flagSource)]);
      assert.equal(ui.doc.querySelectorAll('.legal-rights .citation-link').length, 3);
      assert.equal(ui.doc.querySelectorAll('.legal-warnings .citation-link').length, 1);
      assert.equal(ui.doc.querySelectorAll('.legal-flag .citation-link').length, 1);
      for (const link of links) {
        assert.equal(link.textContent!.trim(), h.text('openLegislation'));
        assert.equal(link.getAttribute('target'), '_blank');
        assert.equal(link.getAttribute('rel'), 'noopener noreferrer');
        assert.ok(link.getAttribute('href')!.startsWith('https://legislatie.just.ro/'));
      }
    } finally { await ui.close(); }
  });
}

test('a report from before #99/#100 shows only the legacy summary/citations, with no placeholder notes', async () => {
  const h = harness({ legal: legacyLegal() }); const ui = await mount(h);
  try {
    const text = ui.doc.body.textContent!;
    assert.ok(text.includes(legacyLegal().summary));
    assert.equal(ui.doc.querySelectorAll('.citation').length, legacyLegal().citations.length);
    assert.equal(ui.doc.querySelectorAll('a[target="_blank"][rel="noopener noreferrer"]').length, 2);
    assert.ok(ui.doc.querySelector('.legal-rights') === null, '.legal-rights should not be shown');
    assert.ok(ui.doc.querySelector('.legal-terms') === null, '.legal-terms should not be shown');
    assert.ok(ui.doc.querySelector('.legal-note') === null, '.legal-note should not be shown');
    for (const key of ['legalSellerUnknown', 'legalTermsUnknown', 'legalNoFlaggedClauses', 'legalIncomplete']) {
      assert.equal(text.includes(h.text(key)), false, key);
    }
  } finally { await ui.close(); }
});

test('the real adapter shows a structured report sent in the backend format', async () => {
  const data = view();
  const h = harness({ legal: { ...analysis().legal, ...data } }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.querySelector('.legal-rights') !== null, '.legal-rights should be shown');
    for (const claims of Object.values(data.rights) as CitedClaim[][]) assert.ok(ui.doc.body.textContent!.includes(claims[0]!.text));
    // anpc_link fails in the shared mock's trust report, so its warning is shown.
    assert.ok(ui.doc.querySelector('.legal-warnings')!.textContent!.includes(data.warnings[0].text));
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')));
    assert.equal(ui.doc.body.textContent!.includes(h.text('legalIncomplete')), false);
  } finally { await ui.close(); }
});

test('a structured report that fails validation shows the summary with the incomplete note', async () => {
  // Nothing structured is recognisable: only an unknown seller kind next to the legacy fields.
  const h = harness({ legal: { ...legacyLegal(), sellerKind: 'someone' } as any }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.body.textContent!.includes(legacyLegal().summary));
    assert.ok(ui.doc.body.textContent!.includes(h.text('legalIncomplete')));
    assert.ok(ui.doc.querySelector('.legal-rights') === null, '.legal-rights should not be shown');
  } finally { await ui.close(); }
});

test('legacy unsafe/nonofficial links retain citation text without clickable anchors', async () => {
  const legal = { summary: '<b>Original backend summary</b>', citations: [
    { ...citation(), link: 'https://example.test/' }, { ...citation(), link: 'javascript:alert(1)' },
    { ...citation(), link: 'http://legislatie.just.ro/' },
    { ...citation(), link: '' },
  ] };
  const ui = await mount(harness({ legal }));
  try {
    assert.ok(ui.doc.body.textContent!.includes(legal.summary));
    assert.ok(ui.doc.querySelector('b') === null, 'b should not be shown');
    assert.equal(ui.doc.querySelectorAll('.citation').length, 4);
    assert.ok(ui.doc.querySelector('a') === null, 'a should not be shown');
  } finally { await ui.close(); }
});

for (const settings of [{ view: {} }, { view: undefined }, { adapterThrows: true }]) {
  test(`invalid optional detail falls back to the legacy report: ${JSON.stringify(settings)}`, async () => {
    const h = harness(settings); const ui = await mount(h);
    try {
      assert.ok(ui.doc.body.textContent!.includes(analysis().legal.summary));
      assert.ok(ui.doc.body.textContent!.includes(h.text('legalIncomplete')));
      assert.equal(ui.doc.body.textContent!.includes('private adapter diagnostic'), false);
    } finally { await ui.close(); }
  });
}

test('a completely missing legal report has its own unavailable state', async () => {
  const h = harness({ legal: null }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.body.textContent!.includes(h.text('noLegalReport')));
    assert.ok(ui.doc.querySelector('.legal-rights') === null, '.legal-rights should not be shown');
    assert.ok(ui.doc.querySelector('.legal-terms') === null, '.legal-terms should not be shown');
  } finally { await ui.close(); }
});

test('an empty legacy citation list remains empty without claiming that terms were checked', async () => {
  const h = harness({ legal: { summary: 'Original backend text.', citations: [] } }); const ui = await mount(h);
  try {
    assert.ok(ui.doc.body.textContent!.includes('Original backend text.'));
    assert.ok(ui.doc.body.textContent!.includes(h.text('noCitations')));
    assert.ok(ui.doc.querySelector('.legal-terms') === null, '.legal-terms should not be shown');
    assert.equal(ui.doc.body.textContent!.includes(h.text('legalNoFlaggedClauses')), false);
  } finally { await ui.close(); }
});

for (const language of ['ro-RO', 'en-GB', 'fr-FR']) {
  test(`legal headings use existing localization and preserve backend language: ${language}`, async () => {
    const data = view(); data.rights.withdrawal[0].text = 'Text original primit de la backend.';
    const h = harness({ language, view: data }); const ui = await mount(h);
    try {
      assert.equal(ui.doc.querySelector('.legal-rights h4')!.textContent,
        language.startsWith('en') ? 'Rights for this purchase' : 'Drepturi pentru această achiziție');
      assert.ok(ui.doc.body.textContent!.includes(data.rights.withdrawal[0].text));
      assert.equal(ui.doc.querySelector('.legal-terms [role="status"]')!.textContent, h.text('legalNoFlaggedClauses'));
    } finally { await ui.close(); }
  });
}

test('the complete popup keeps anonymous analysis, badges, all tabs and keyboard navigation', async () => {
  const h = harness({ app: true, view: view() }); const ui = await mount(h);
  try {
    // GET_ME (#114) only reads the account; signed out, the analysis flow is unchanged.
    assert.deepEqual(h.messages.map((message) => message.type).filter((type) => type !== 'GET_ME'), ['EXTRACT_PAGE', 'ANALYZE', 'SHOW_BADGES']);
    const tabs = [...ui.doc.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
    assert.equal(tabs.length, 3);
    assert.equal(ui.doc.getElementById('result-panel-images')!.hidden, false);
    await act(async () => { tabs[0]!.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'End', bubbles: true, cancelable: true })); });
    assert.equal(tabs[2]!.getAttribute('aria-selected'), 'true');
    assert.ok(ui.doc.activeElement === tabs[2], 'the third tab should have focus');
    assert.equal(ui.doc.getElementById('result-panel-legal')!.hidden, false);
    assert.ok(ui.doc.querySelector('.legal-rights'));
    await act(async () => { tabs[2]!.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true })); });
    assert.equal(ui.doc.getElementById('result-panel-seller')!.hidden, false);
    await act(async () => { tabs[1]!.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'Home', bubbles: true, cancelable: true })); });
    assert.equal(ui.doc.getElementById('result-panel-images')!.hidden, false);
    assert.equal(h.messages.filter((message) => message.type === 'ANALYZE').length, 1);
  } finally { await ui.close(); }
});
