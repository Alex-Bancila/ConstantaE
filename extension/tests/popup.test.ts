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
import type { AnalysisResponse, PageData } from '../lib/types';
import type { Message, Reply } from '../lib/messages';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const json = (file: string) => JSON.parse(readFileSync(path.resolve(root, file), 'utf8'));
const catalogs = { ro: json('public/_locales/ro/messages.json'), en: json('public/_locales/en/messages.json') };
const product = (): PageData => json('../shared/example-page.json');
const result = (): AnalysisResponse => json('../shared/mock-analysis.json');
const nonProduct = (): PageData => ({ ...product(), url: 'https://example.test/article', site: 'example.test', title: 'An article',
  price: null, currency: null, seller: { name: null, cui: null } });
const emptyResult = (): AnalysisResponse => ({ analysisId: 'empty', status: 'done', images: [], trust: null, legal: null, photoSummary: null });
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
// Compare page elements with assert.ok(a === b), never assert.equal(element, ...): when that
// fails, Node prints the element with React's whole component tree, which can use many GB.

interface Options {
  page: PageData;
  language: string;
  dev: boolean;
  tabUrl?: string;
  noTab?: boolean;
  extract?: () => Promise<Reply<PageData>>;
  backendFailure?: boolean;
  response?: AnalysisResponse;
  pending?: boolean;
  pendingForever?: boolean;
}

// Run actual popup/modules with real React in JSDOM. Browser messages and timers
// are controlled here; no backend, content-script injection or browser is started.
function harness(settings: Partial<Options> = {}) {
  const options: Options = { page: product(), language: 'en-US', dev: false, ...settings };
  const catalog = options.language.startsWith('en') ? catalogs.en : catalogs.ro;
  const messages: Message[] = [];
  const timers = new Map<number, { callback: () => void; ms: number }>();
  let nextTimer = 0;
  function text(key: string, substitutions?: string | string[]) {
    const entry = catalog[key];
    assert.ok(entry, 'Missing translation: ' + key);
    const values = Array.isArray(substitutions) ? substitutions : [substitutions];
    return entry.message.replace(/\$([a-z_]+)\$/gi, (_: string, name: string) =>
      entry.placeholders[name.toLowerCase()].content.replace(/\$(\d)/g,
        (_: string, index: string) => values[Number(index) - 1] ?? ''));
  }
  function analysis(): AnalysisResponse {
    if (options.response) return structuredClone(options.response);
    const data = result();
    data.images = options.page.images.filter((url) => url.trim()).map((url, index) => ({
      ...data.images[index % data.images.length]!, url,
    }));
    return data;
  }
  const browser = {
    i18n: { getUILanguage: () => options.language, getMessage: text },
    // Test-only capability for #113 once it is merged; no real script is injected.
    scripting: { executeScript: async () => [] },
    tabs: {
      query: async () => options.noTab ? [] : [{ id: 17, url: options.tabUrl ?? options.page.url }],
      sendMessage: async (tabId: number, message: Message) => {
        assert.equal(tabId, 17);
        messages.push(message);
        if (message.type === 'EXTRACT_PAGE') return options.extract ? options.extract() : { ok: true, data: structuredClone(options.page) };
        return { ok: true, data: undefined };
      },
    },
    runtime: { id: 'test-extension', getURL: (file: string) => 'chrome-extension://test-extension' + file,
      onMessage: { addListener() {}, removeListener() {} },
      sendMessage: async (message: Message) => {
      // Other popup features can restore their state independently of analysis.
      if (!['ANALYZE', 'GET_ANALYSIS'].includes(message.type)) return { ok: true, data: null };
      // Browser messaging copies data into the receiving context.
      messages.push(structuredClone(message));
      if (options.backendFailure) return { ok: false, error: text('errorBackendUnreachable', 'https://api.example.test') };
      const data = analysis();
      if (options.pendingForever || (options.pending && message.type === 'ANALYZE')) data.status = 'pending';
      return { ok: true, data };
    } },
  };
  const cache = new Map<string, { exports: any }>();
  function load(file: string): any {
    const full = path.resolve(root, file);
    if (cache.has(full)) return cache.get(full)!.exports;
    if (full.endsWith('.json')) return JSON.parse(readFileSync(full, 'utf8'));
    const mod = { exports: {} };
    cache.set(full, mod);
    const source = readFileSync(full, 'utf8')
      .replaceAll('import.meta.env.DEV', JSON.stringify(options.dev))
      .replaceAll('import.meta.env.WXT_USE_MOCK', '"false"');
    const code = ts.transpileModule(source, { fileName: full, compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
    } }).outputText;
    const localRequire = (id: string): any => {
      if (id === 'wxt/browser') return { browser };
      if (!id.startsWith('.') && !id.startsWith('@/')) return require(id);
      let next = id.startsWith('@/') ? path.resolve(root, id.slice(2)) : path.resolve(path.dirname(full), id);
      if (!path.extname(next)) next += existsSync(next + '.tsx') ? '.tsx' : '.ts';
      return load(next);
    };
    vm.runInNewContext(code, {
      module: mod, exports: mod.exports, require: localRequire, URL, Error,
      setTimeout(callback: () => void, ms: number) { const id = ++nextTimer; timers.set(id, { callback, ms }); return id; },
      clearTimeout(id: number) { timers.delete(id); },
    }, { filename: full });
    return mod.exports;
  }
  return { options, messages, text, load,
    analyses: () => messages.filter((message) => message.type === 'ANALYZE'),
    advance(ms: number) {
      const entry = [...timers].find(([, timer]) => timer.ms === ms);
      assert.ok(entry, 'Missing timer: ' + ms);
      timers.delete(entry[0]);
      entry[1].callback();
    },
  };
}

async function mount(h: ReturnType<typeof harness>) {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>');
  const values = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const previous = Object.fromEntries(Object.keys(values).map((key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  for (const [key, value] of Object.entries(values)) Object.defineProperty(globalThis, key, { configurable: true, value, writable: true });
  const { createRoot } = await import('react-dom/client');
  const App = h.load('entrypoints/popup/App.tsx').default;
  const reactRoot = createRoot(dom.window.document.getElementById('root')!);
  await act(async () => { reactRoot.render(React.createElement(React.StrictMode, null, React.createElement(App))); await tick(); });
  const doc = dom.window.document;
  return {
    doc,
    async click(key: string) {
      const button = [...doc.querySelectorAll('button')].find((element) => element.textContent?.trim() === h.text(key));
      assert.ok(button, 'Missing button: ' + key);
      await act(async () => { button.click(); await tick(); });
    },
    async mode(value: 'demo' | 'live') {
      await act(async () => {
        const select = doc.querySelector('select')!;
        select.value = value;
        select.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
        await tick();
      });
    },
    async advance(ms: number) { await act(async () => { h.advance(ms); await tick(); }); },
    field(key: string) {
      const label = [...doc.querySelectorAll('.extracted-fields dt')].find((element) => element.textContent === h.text(key));
      assert.ok(label, 'Missing field: ' + key);
      return label.parentElement!.querySelector('dd')!.textContent;
    },
    async close() {
      await act(async () => reactRoot.unmount());
      dom.window.close();
      for (const key of Object.keys(values)) {
        if (previous[key]) Object.defineProperty(globalThis, key, previous[key]!);
        else Reflect.deleteProperty(globalThis, key);
      }
    },
  };
}

test('a complete product is analysed automatically with unchanged messages, data and badges', async () => {
  const h = harness();
  const ui = await mount(h);
  try {
    assert.deepEqual(h.messages.map((message) => message.type), ['EXTRACT_PAGE', 'ANALYZE', 'SHOW_BADGES']);
    assert.deepEqual(h.analyses()[0]!.page, { ...h.options.page, language: 'en' });
    assert.equal(ui.doc.querySelector('.product-summary h2')!.textContent, h.options.page.title);
    assert.equal(ui.doc.querySelector('.product-price')!.textContent, '1,200 RON');
    assert.ok(ui.doc.querySelector('.extracted-fields') === null, '.extracted-fields should not be shown');
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.ok(ui.doc.querySelector('.non-product-state') === null, '.non-product-state should not be shown');
  } finally { await ui.close(); }
});

test('popup layout keeps account, product, overview, tabs, Save analysis and disclaimer in order', async () => {
  const h = harness();
  const ui = await mount(h);
  try {
    const header = ui.doc.querySelector('.popup-header')!;
    const account = ui.doc.querySelector('.account-panel')!;
    const main = ui.doc.querySelector('.popup-main')!;
    const product = ui.doc.querySelector('.product-summary')!;
    const results = ui.doc.querySelector('.analysis-results')!;
    const save = ui.doc.querySelector('.save-analysis')!;
    const footer = ui.doc.querySelector('.popup-footer')!;
    assert.equal(header.querySelector('h1')!.textContent, 'ConstantaE');
    assert.equal(header.querySelector('.header-caption')!.textContent, h.text('productReview'));
    assert.ok(header.nextElementSibling === account, 'the account panel should follow the header');
    assert.ok(account.nextElementSibling === main, '.popup-main should follow the account panel');
    assert.equal(main.firstElementChild?.classList.contains('listing-toolbar'), true);
    assert.ok(main.firstElementChild?.nextElementSibling === product, 'the product summary should follow the listing toolbar');
    assert.ok(product.compareDocumentPosition(results) & ui.doc.defaultView!.Node.DOCUMENT_POSITION_FOLLOWING);
    assert.equal(results.firstElementChild?.classList.contains('overview-heading'), true);
    assert.ok(results.querySelector('.overview-heading [role="status"]'));
    assert.ok(results.querySelector('.overview-metrics')!.nextElementSibling === results.querySelector('[role="tablist"]'), 'the tabs should follow the overview metrics');
    const panels = results.querySelectorAll('[role="tabpanel"]');
    assert.equal(panels.length, 3);
    assert.ok(panels[2]!.compareDocumentPosition(save) & ui.doc.defaultView!.Node.DOCUMENT_POSITION_FOLLOWING);
    assert.ok(results.nextElementSibling === save, 'the save button should follow the results');
    assert.ok(save.nextElementSibling === footer, 'the footer should follow the save button');
    assert.ok(main.lastElementChild === footer, 'the footer should be last in .popup-main');
    assert.ok(ui.doc.querySelector('.popup-shell')!.lastElementChild === main, '.popup-main should be last in .popup-shell');
  } finally { await ui.close(); }
});

test('a title and generic images alone require confirmation without contacting the backend', async () => {
  const h = harness({ page: nonProduct() });
  const ui = await mount(h);
  try {
    assert.equal(h.analyses().length, 0);
    assert.equal(ui.doc.querySelector('#non-product-heading')!.textContent, h.text('nonProductPage'));
    assert.ok(ui.doc.querySelector('[role="alert"]') === null, '[role="alert"] should not be shown');
    assert.equal(ui.field('fieldTitle'), h.text('fieldFound'));
    assert.equal(ui.field('fieldPrice'), h.text('fieldMissing'));
    assert.equal(ui.field('tabSeller'), h.text('fieldMissing'));
    assert.equal(ui.field('tabImages'), '2 images');
    await ui.click('analyzeAnyway');
    assert.equal(h.analyses().length, 1);
    assert.deepEqual(h.analyses()[0]!.page, { ...h.options.page, language: 'en' });
    assert.equal(h.messages.filter((message) => message.type === 'EXTRACT_PAGE').length, 2);
    assert.ok(h.messages.some((message) => message.type === 'SHOW_BADGES'));
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
  } finally { await ui.close(); }
});

for (const missing of ['price', 'seller', 'images', 'title', 'multiple'] as const) {
  test(`partial product: missing ${missing} is shown accurately`, async () => {
    const page = product();
    if (missing === 'price') page.price = null;
    if (missing === 'seller' || missing === 'multiple') page.seller = { name: null, cui: null };
    if (missing === 'images' || missing === 'multiple') page.images = [];
    if (missing === 'title' || missing === 'multiple') page.title = null;
    const h = harness({ page });
    const ui = await mount(h);
    try {
      assert.equal(h.analyses().length, 1);
      assert.deepEqual(h.analyses()[0]!.page, { ...page, language: 'en' });
      assert.ok(ui.doc.querySelector('.partial-product-data'));
      assert.equal(ui.field('fieldTitle'), h.text(page.title ? 'fieldFound' : 'fieldMissing'));
      assert.equal(ui.field('fieldPrice'), h.text(page.price === null ? 'fieldMissing' : 'fieldFound'));
      assert.equal(ui.field('tabSeller'), h.text(page.seller.name ? 'fieldFound' : 'fieldMissing'));
      assert.equal(ui.field('tabImages'), page.images.length ? '2 images' : h.text('fieldMissing'));
      if (!page.images.length) assert.ok(ui.doc.body.textContent!.includes(h.text('noImages')));
    } finally { await ui.close(); }
  });
}

test('zero prices remain valid and whitespace-only title, seller and images are marked missing', async () => {
  const page = { ...product(), title: '  ', price: 0, seller: { name: '  ', cui: null }, images: ['', ' '] };
  const h = harness({ page });
  const ui = await mount(h);
  try {
    assert.equal(h.analyses().length, 1);
    assert.equal(ui.doc.querySelector('.product-price')!.textContent, '0 RON');
    for (const key of ['fieldTitle', 'tabSeller', 'tabImages']) assert.equal(ui.field(key), h.text('fieldMissing'));
    assert.equal(ui.field('fieldPrice'), h.text('fieldFound'));
    assert.deepEqual(h.analyses()[0]!.page, { ...page, language: 'en' });
  } finally { await ui.close(); }
});

test('a company identifier is shown faithfully but alone does not prove a product page', async () => {
  const page = { ...nonProduct(), seller: { name: null, cui: 'RO12345678' } };
  const h = harness({ page });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelector('.product-seller')!.textContent, page.seller.cui);
    assert.equal(ui.field('tabSeller'), h.text('fieldFound'));
    assert.equal(h.analyses().length, 0);
  } finally { await ui.close(); }
});

test('an entirely empty extraction can be explicitly analysed and render empty results safely', async () => {
  const page = { ...nonProduct(), title: null, images: [] };
  const h = harness({ page, response: emptyResult() });
  const ui = await mount(h);
  try {
    assert.equal(h.analyses().length, 0);
    for (const key of ['fieldTitle', 'fieldPrice', 'tabSeller', 'tabImages']) assert.equal(ui.field(key), h.text('fieldMissing'));
    await ui.click('analyzeAnyway');
    assert.ok(ui.doc.body.textContent!.includes(h.text('noAnalysisResults')));
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.equal(ui.doc.querySelectorAll('.overview-metrics dd')[0]!.textContent, h.text('notAvailable'));
    assert.ok(ui.doc.body.textContent!.includes(h.text('noTrustAssessment')));
    assert.ok(ui.doc.body.textContent!.includes(h.text('noLegalReport')));
  } finally { await ui.close(); }
});

for (const url of ['chrome://settings/', 'about:blank', 'chrome-extension://other/popup.html', 'https://chromewebstore.google.com/detail/test']) {
  test(`inaccessible page: ${url}`, async () => {
    const h = harness({ tabUrl: url });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorInaccessiblePage')));
      assert.ok(ui.doc.querySelector('.non-product-state') === null, '.non-product-state should not be shown');
      assert.equal(h.messages.length, 0);
    } finally { await ui.close(); }
  });
}

for (const failure of ['rejected', 'content-error', 'invalid-data'] as const) {
  test(`extraction failure (${failure}) is an error, not a non-product result`, async () => {
    const h = harness({ extract: async () => {
      if (failure === 'rejected') throw new Error('No receiving end');
      if (failure === 'content-error') return { ok: false, error: 'Extraction failed' };
      return { ok: true, data: undefined as unknown as PageData };
    } });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorUnsupportedPage')));
      assert.ok(ui.doc.querySelector('.non-product-state') === null, '.non-product-state should not be shown');
      assert.ok(ui.doc.querySelector('.product-summary') === null, '.product-summary should not be shown');
      assert.equal(h.analyses().length, 0);
    } finally { await ui.close(); }
  });
}

test('backend failure after confirmation retains product information and a retry works', async () => {
  const h = harness({ page: nonProduct(), backendFailure: true });
  const ui = await mount(h);
  try {
    await ui.click('analyzeAnyway');
    assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorBackendUnreachable', 'https://api.example.test')));
    assert.equal(ui.doc.querySelector('.product-summary h2')!.textContent, h.options.page.title);
    assert.equal(ui.doc.querySelectorAll('.error-state button').length, 1);
    h.options.backendFailure = false;
    await ui.click('tryAgain');
    assert.equal(h.analyses().length, 2);
    assert.ok(ui.doc.querySelector('[role="alert"]') === null, '[role="alert"] should not be shown');
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
  } finally { await ui.close(); }
});

test('confirmation cannot be reused for a different page', async () => {
  const h = harness({ page: nonProduct() });
  const ui = await mount(h);
  try {
    h.options.page = { ...nonProduct(), url: 'https://example.test/other-article', title: 'Another article' };
    await ui.click('analyzeAnyway');
    assert.equal(h.analyses().length, 0);
    assert.equal(ui.doc.querySelector('.product-summary h2')!.textContent, 'Another article');
    assert.ok(ui.doc.querySelector('.non-product-state'));
  } finally { await ui.close(); }
});

test('an incomplete backend response is recoverable without inventing missing analysis results', async () => {
  const h = harness({ page: nonProduct(), response: { analysisId: 'invalid', status: 'done' } as AnalysisResponse });
  const ui = await mount(h);
  try {
    await ui.click('analyzeAnyway');
    assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorInvalidAnalysis')));
    assert.ok(ui.doc.querySelector('.analysis-results') === null, '.analysis-results should not be shown');
    h.options.response = { ...emptyResult(), legal: { summary: 'Original backend report', citations: [] } };
    await ui.click('tryAgain');
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.equal(ui.doc.querySelectorAll('.overview-metrics dd')[0]!.textContent, h.text('notAvailable'));
    assert.equal(ui.doc.querySelectorAll('.overview-metrics dd')[1]!.textContent, h.text('notAvailable'));
    assert.ok(ui.doc.getElementById('result-panel-legal')!.textContent!.includes('Original backend report'));
    assert.ok(ui.doc.getElementById('result-panel-legal')!.textContent!.includes(h.text('noCitations')));
  } finally { await ui.close(); }
});

test('a trust report without enough checks shows no score and explains why', async () => {
  const response = result();
  response.trust = {
    score: null,
    checks: [{ id: 'https', passed: true, message: 'The site uses HTTPS.' }],
    notices: ['Consumer protection law does not apply to sales between private individuals.'],
  };
  const h = harness({ response });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelectorAll('.overview-metrics dd')[1]!.textContent, h.text('notAvailable'));
    assert.ok(ui.doc.querySelector('.trust-score') === null, '.trust-score should not be shown');
    assert.ok(ui.doc.body.textContent!.includes(h.text('trustScoreInsufficientChecks')));
    assert.ok(ui.doc.body.textContent!.includes(response.trust.notices[0]!));
    assert.ok(ui.doc.getElementById('result-panel-seller')!.textContent!.includes('The site uses HTTPS.'));
  } finally { await ui.close(); }
});

test('non-string trust notices are rejected as an invalid backend response', async () => {
  const response = result();
  response.trust!.notices = [42] as unknown as string[];
  const h = harness({ response });
  const ui = await mount(h);
  try {
    assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorInvalidAnalysis')));
    assert.ok(ui.doc.querySelector('.analysis-results') === null, '.analysis-results should not be shown');
  } finally { await ui.close(); }
});

test('pending analysis keeps the existing one-second polling and badge flow', async () => {
  const h = harness({ page: nonProduct(), pending: true });
  const ui = await mount(h);
  try {
    await ui.click('analyzeAnyway');
    assert.ok(ui.doc.querySelector('.loading-state [class*="animate-spin"]'));
    assert.ok(ui.doc.querySelector('.product-summary'));
    assert.ok(ui.doc.querySelector('.photo-summary') === null, '.photo-summary should not be shown');
    await ui.advance(1000);
    assert.deepEqual(h.messages.map((message) => message.type), ['EXTRACT_PAGE', 'EXTRACT_PAGE', 'ANALYZE', 'GET_ANALYSIS', 'SHOW_BADGES']);
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.equal(ui.doc.querySelector('.photo-summary p')!.textContent, result().photoSummary);
  } finally { await ui.close(); }
});

test('polling still stops after sixty attempts with a useful retry state', async () => {
  const h = harness({ pendingForever: true });
  const ui = await mount(h);
  try {
    for (let poll = 0; poll < 60; poll++) await ui.advance(1000);
    assert.equal(h.messages.filter((message) => message.type === 'GET_ANALYSIS').length, 60);
    assert.ok(ui.doc.querySelector('[role="alert"]')!.textContent!.includes(h.text('errorAnalysisTimeout')));
    assert.equal(h.messages.some((message) => message.type === 'SHOW_BADGES'), false);
  } finally { await ui.close(); }
});

test('Demo/Live changes ignore late extraction results and preserve the development demo', async () => {
  const h = harness({ dev: true });
  const ui = await mount(h);
  try {
    await ui.mode('demo');
    await ui.click('runDemoAnalysis');
    await ui.advance(900);
    assert.ok(ui.doc.querySelector('.analysis-results'));
    assert.equal(ui.doc.querySelector<HTMLButtonElement>('.save-analysis button')!.disabled, true);
    await ui.mode('live');
    let finish!: (value: Reply<PageData>) => void;
    h.options.extract = () => new Promise((resolve) => { finish = resolve; });
    const before = h.analyses().length;
    await ui.click('analyzeCurrentPage');
    await ui.mode('demo');
    await act(async () => { finish({ ok: true, data: nonProduct() }); await tick(); });
    assert.equal(h.analyses().length, before);
    assert.ok(ui.doc.querySelector('.non-product-state') === null, '.non-product-state should not be shown');
    assert.ok(ui.doc.querySelector('.product-summary') === null, '.product-summary should not be shown');
  } finally { await ui.close(); }
});

for (const language of ['ro-RO', 'en-GB', 'fr-FR']) {
  test(`non-product and partial-field messages are localized for ${language}`, async () => {
    const h = harness({ language, page: nonProduct() });
    const ui = await mount(h);
    try {
      assert.equal(ui.doc.querySelector('#non-product-heading')!.textContent, h.text('nonProductPage'));
      assert.equal(ui.field('fieldPrice'), h.text('fieldMissing'));
      assert.equal(ui.field('tabImages'), language.startsWith('en') ? '2 images' : '2 imagini');
      await ui.click('analyzeAnyway');
      assert.equal(ui.doc.querySelector('[role="tab"]')!.textContent, h.text('tabImages'));
      assert.equal(h.analyses()[0]!.page.language, language.startsWith('en') ? 'en' : 'ro');
    } finally { await ui.close(); }
  });
}

test('the shared mock photo summary appears below the Images heading and above unchanged image scores', async () => {
  const h = harness();
  const mock = h.load('lib/mock.ts').mockAnalysis(h.options.page) as AnalysisResponse;
  assert.equal(mock.photoSummary, result().photoSummary);
  const ui = await mount(h);
  try {
    const panel = ui.doc.getElementById('result-panel-images')!;
    const summary = panel.querySelector('.photo-summary')!;
    assert.ok(summary);
    assert.ok(summary.previousElementSibling === panel.querySelector('.section-heading'), 'the photo summary should follow the section heading');
    assert.equal(summary.querySelector('p')!.textContent, mock.photoSummary);
    const rows = [...panel.querySelectorAll('.image-row')];
    assert.equal(rows.length, mock.images.length);
    // Signals are shown through the i18n formatter (formatSignals); the model-score tail
    // (model id) is dropped. The harness runs in English, so this is the English wording.
    const expectedSignals = [
      'No camera EXIF data · Model score: 0.87',
      'Camera EXIF data present (Canon EOS 250D)',
    ];
    rows.forEach((row, index) => {
      assert.ok(summary.compareDocumentPosition(row) & ui.doc.defaultView!.Node.DOCUMENT_POSITION_FOLLOWING);
      assert.equal(row.querySelector('.image-probability')!.textContent, `${Math.round(mock.images[index]!.aiProbability * 100)}%`);
      assert.equal(row.querySelector('img')!.getAttribute('src'), mock.images[index]!.url);
      assert.equal(row.querySelector('.image-signals')!.textContent, expectedSignals[index]);
    });
  } finally { await ui.close(); }
});

for (const [name, photoSummary] of [
  ['null', null], ['missing', undefined], ['empty', ''], ['whitespace', ' \n\t '],
] as const) {
  test(`photo summary ${name}: no summary block is rendered and image scores remain`, async () => {
    // Older responses omit the field entirely, even though the current contract includes it.
    const data: Partial<AnalysisResponse> = result();
    if (photoSummary === undefined) delete data.photoSummary;
    else data.photoSummary = photoSummary;
    const ui = await mount(harness({ response: data as AnalysisResponse }));
    try {
      assert.ok(ui.doc.querySelector('.photo-summary') === null, '.photo-summary should not be shown');
      assert.deepEqual([...ui.doc.querySelectorAll('.image-probability')].map((element) => element.textContent), ['87%', '12%']);
    } finally { await ui.close(); }
  });
}

test('empty images without a photo summary keep the existing empty-image state', async () => {
  const h = harness({ response: emptyResult() });
  const ui = await mount(h);
  try {
    const panel = ui.doc.getElementById('result-panel-images')!;
    assert.ok(panel.querySelector('.photo-summary') === null, '.photo-summary should not be shown');
    assert.ok(panel.querySelector('.image-row') === null, '.image-row should not be shown');
    assert.ok(panel.textContent!.includes(h.text('noImages')));
    assert.ok(panel.textContent!.includes(h.text('aiDisclaimer')));
  } finally { await ui.close(); }
});

test('a supplied photo summary does not hide the empty-image state', async () => {
  const photoSummary = 'The backend could not score these photos.';
  const h = harness({ response: { ...emptyResult(), photoSummary } });
  const ui = await mount(h);
  try {
    const panel = ui.doc.getElementById('result-panel-images')!;
    assert.equal(panel.querySelector('.photo-summary p')!.textContent, photoSummary);
    assert.ok(panel.textContent!.includes(h.text('noImages')));
  } finally { await ui.close(); }
});

test('photo summaries are rendered faithfully as plain text, never as HTML', async () => {
  const photoSummary = '  <img src="invalid" onerror="alert(1)"><script>alert(1)</script> & text  ';
  const ui = await mount(harness({ response: { ...result(), photoSummary } }));
  try {
    const summary = ui.doc.querySelector('.photo-summary')!;
    assert.equal(summary.querySelector('p')!.textContent, photoSummary);
    assert.ok(summary.querySelector('img, script') === null, 'img, script should not be shown');
  } finally { await ui.close(); }
});

for (const [language, expected] of [
  ['ro', 'ro'], ['ro-RO', 'ro'], ['en', 'en'], ['en-US', 'en'], ['en-GB', 'en'], ['fr-FR', 'ro'],
] as const) {
  test(`photo summary label and analysis request use the browser UI language: ${language}`, async () => {
    const page = product();
    delete page.language;
    const photoSummary = 'Original backend text, displayed without translation.';
    const h = harness({ language, page, response: { ...result(), photoSummary } });
    const ui = await mount(h);
    try {
      assert.equal(h.analyses()[0]!.page.language, expected);
      assert.equal(page.language, undefined);
      assert.equal(ui.doc.querySelector('.photo-summary h4')!.textContent,
        expected === 'en' ? 'Photo summary' : 'Rezumatul fotografiilor');
      assert.equal(ui.doc.querySelector('.photo-summary p')!.textContent, photoSummary);
    } finally { await ui.close(); }
  });
}

test('all result tabs and keyboard navigation preserve the photo summary and raw backend reports', async () => {
  const h = harness();
  const ui = await mount(h);
  try {
    const tabs = [...ui.doc.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
    await act(async () => { tabs[0]!.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'End', bubbles: true, cancelable: true })); });
    assert.equal(tabs[2]!.getAttribute('aria-selected'), 'true');
    assert.ok(ui.doc.activeElement === tabs[2], 'the third tab should have focus');
    assert.equal(ui.doc.getElementById('result-panel-images')!.hidden, true);
    // The shared mock sends a structured report (#99/#100), shown as rights, warnings and clauses.
    const legalRights = (result().legal as unknown as { rights: { withdrawal: Array<{ text: string }> } }).rights;
    assert.ok(ui.doc.getElementById('result-panel-legal')!.textContent!.includes(legalRights.withdrawal[0]!.text));
    const legalLinks = ui.doc.querySelectorAll('#result-panel-legal a').length;
    assert.ok(legalLinks > 0, 'the legal panel should link to the cited articles');
    assert.equal(ui.doc.querySelectorAll('#result-panel-legal a[rel="noopener noreferrer"]').length, legalLinks);
    await ui.click('tabSeller');
    assert.equal(tabs[1]!.getAttribute('aria-selected'), 'true');
    assert.equal(ui.doc.getElementById('result-panel-seller')!.hidden, false);
    assert.ok(ui.doc.getElementById('result-panel-seller')!.textContent!.includes(result().trust!.checks[0]!.message));
    await act(async () => { tabs[1]!.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'Home', bubbles: true, cancelable: true })); });
    assert.equal(tabs[0]!.getAttribute('aria-selected'), 'true');
    assert.ok(ui.doc.activeElement === tabs[0], 'the first tab should have focus');
    assert.equal(ui.doc.getElementById('result-panel-images')!.hidden, false);
    assert.equal(ui.doc.querySelector('.photo-summary p')!.textContent, result().photoSummary);
  } finally { await ui.close(); }
});

test('the footer links to the privacy policy in a new tab', async () => {
  for (const language of ['en-US', 'ro-RO']) {
    const h = harness({ language });
    const ui = await mount(h);
    try {
      const link = ui.doc.querySelector<HTMLAnchorElement>('.popup-footer a')!;
      assert.equal(link.textContent, h.text('privacyPolicy'));
      assert.equal(link.href, 'https://github.com/Alex-Bancila/ConstantaE/blob/main/docs/privacy-policy.md');
      assert.equal(link.target, '_blank');
      assert.equal(link.rel, 'noopener noreferrer');
    } finally { await ui.close(); }
  }
});

test('the store accepts the extension description in every language', () => {
  // Chrome rejects a manifest whose description is longer than 132 characters.
  for (const catalog of Object.values(catalogs)) assert.ok([...catalog.extensionDescription.message].length <= 132, catalog.extensionDescription.message);
});

test('catalog keys and placeholders match and contain no old site-specific guidance', () => {
  assert.deepEqual(Object.keys(catalogs.ro).sort(), Object.keys(catalogs.en).sort());
  for (const key of Object.keys(catalogs.ro)) {
    assert.ok(catalogs.ro[key].message);
    assert.ok(catalogs.en[key].message);
    assert.deepEqual(catalogs.ro[key].placeholders, catalogs.en[key].placeholders);
    assert.doesNotMatch(catalogs.ro[key].message, /OLX|eMAG/i);
    assert.doesNotMatch(catalogs.en[key].message, /OLX|eMAG/i);
  }
});
