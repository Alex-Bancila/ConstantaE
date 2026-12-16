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
import type { SavedPageSummary } from '../lib/saved-pages';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const json = (file: string) => JSON.parse(readFileSync(path.resolve(root, file), 'utf8'));
const user = { id: 'user-1', email: 'ana@example.ro' };
const token = 'test-session-not-for-ui';
const credentials = { email: user.email, password: 'a test password' };
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
// Compare page elements with assert.ok(a === b), never assert.equal(element, ...): when that
// fails, Node prints the element with React's whole component tree, which can use many GB.
const response = (data: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(data), { status });
const entry = (id: string, day: number): SavedPageSummary => ({
  id, title: `Product ${id}`, site: 'example.test', url: `https://example.test/${id}`,
  savedAt: `2026-12-${String(day).padStart(2, '0')}T10:00:00Z`,
  scores: { imageProbability: 0.87, sellerScore: 40, legalSources: 2 },
});

const accountExport = (entries: SavedPageSummary[]) => ({
  exportedAt: '2026-12-16T10:00:00Z', user: { ...user, createdAt: '2026-11-01T09:00:00Z' },
  savedAnalyses: entries.map((item) => ({ ...item, analysisId: `analysis-${item.id}`, result: { analysisId: `analysis-${item.id}` } })),
});
const accountActions = [{ type: 'EXPORT_ACCOUNT' }, { type: 'DELETE_ACCOUNT' }];
// Same format as the options page: the local date of the export.
const exportName = (now: Date) => `constantae-export-${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}.json`;

interface Settings {
  signedIn?: boolean;
  surface?: 'popup' | 'options';
  language?: string;
  mock?: boolean;
  entries?: SavedPageSummary[];
  listPayload?: unknown;
  detailPayload?: unknown;
  fetch?: (url: string, init: RequestInit, next: () => Response) => Promise<Response>;
}

function harness(settings: Settings = {}) {
  const sender = { id: 'test-extension', url: `chrome-extension://test-extension/${settings.surface ?? 'options'}.html` };
  const workerSender = { ...sender, url: 'chrome-extension://test-extension/background.js' };
  const stored: Record<string, unknown> = settings.signedIn ? { sessionToken: token } : {};
  const entries = settings.entries ?? [entry('middle', 5), entry('newest', 10), entry('oldest', 1)];
  const requests: Array<{ url: string; init: RequestInit }> = [];
  const messages: Array<{ type: string; [key: string]: any }> = [];
  const listeners = new Set<(message: any, sender: any, respond: (value: any) => void) => boolean | void>();
  const catalog = json(`public/_locales/${(settings.language ?? 'en-GB').startsWith('en') ? 'en' : 'ro'}/messages.json`);
  let storageReads = 0;
  let access = '';
  let optionsOpened = 0;
  function text(key: string, substitutions?: string | string[]) {
    const item = catalog[key];
    assert.ok(item, 'Missing message: ' + key);
    const values = Array.isArray(substitutions) ? substitutions : [substitutions];
    return item.message.replace(/\$([a-z_]+)\$/gi, (_: string, name: string) =>
      item.placeholders[name.toLowerCase()].content.replace(/\$(\d)/g,
        (_: string, index: string) => values[Number(index) - 1] ?? ''));
  }
  async function send(message: any, from: any = sender): Promise<any> {
    messages.push(structuredClone(message));
    return new Promise((resolve) => {
      let pending = false;
      for (const listener of listeners) pending = listener(message, from, (value) => resolve(structuredClone(value))) === true || pending;
      if (!pending) resolve(undefined);
    });
  }
  function backend(url: string, init: RequestInit): Response {
    const parsed = new URL(url);
    if (parsed.pathname === '/me' && init.method === 'DELETE') { entries.length = 0; return response(null, 204); }
    if (parsed.pathname === '/me') return response(user);
    if (parsed.pathname === '/me/export') return response(accountExport(entries));
    if (parsed.pathname === '/auth/login' || parsed.pathname === '/auth/signup') {
      return response({ user, token, expiresAt: '2099-01-01T00:00:00Z' });
    }
    if (parsed.pathname === '/auth/logout') return response(null, 204);
    if (parsed.pathname.startsWith('/analyze')) return response(json('../shared/mock-analysis.json'));
    if (parsed.pathname === '/me/analyses' && init.method === 'POST') {
      const { analysisId } = JSON.parse(init.body as string);
      const saved = entry(`saved-${analysisId}`, 10);
      entries.push(saved);
      // The backend answers with the saved entry; the extension does not need it.
      return response({ ...saved, analysisId }, 201);
    }
    if (parsed.pathname === '/me/analyses') {
      if (settings.listPayload !== undefined) return response(settings.listPayload);
      const sorted = [...entries].sort((a, b) => Date.parse(b.savedAt) - Date.parse(a.savedAt));
      // Two per page, in reverse order on purpose: the extension must still show newest first.
      const start = parsed.searchParams.get('cursor') === 'page-two' ? 2 : 0;
      return response({ items: sorted.slice(start, start + 2).reverse().map((item) => ({ ...item, analysisId: `analysis-${item.id}` })),
        nextCursor: start + 2 < sorted.length ? 'page-two' : null });
    }
    const id = decodeURIComponent(parsed.pathname.slice('/me/analyses/'.length));
    const index = entries.findIndex((item) => item.id === id);
    if (index < 0) return response({}, 404);
    if (init.method === 'DELETE') { entries.splice(index, 1); return response(null, 204); }
    return response(settings.detailPayload ?? { entry: { ...entries[index], analysisId: `analysis-${id}` },
      analysis: { ...json('../shared/mock-analysis.json'), analysisId: `analysis-${id}` } });
  }
  const browser = {
    i18n: { getUILanguage: () => settings.language ?? 'en-GB', getMessage: text },
    runtime: { id: sender.id, getURL: (file: string) => 'chrome-extension://test-extension' + file,
      sendMessage: send, openOptionsPage: async () => { optionsOpened++; },
      onMessage: { addListener: (listener: any) => listeners.add(listener), removeListener: (listener: any) => listeners.delete(listener) } },
    storage: { local: {
      async setAccessLevel({ accessLevel }: { accessLevel: string }) { access = accessLevel; },
      async get(key: string) { storageReads++; return { [key]: stored[key] }; },
      async set(value: object) { assert.equal(access, 'TRUSTED_CONTEXTS'); Object.assign(stored, value); },
      async remove(key: string) { delete stored[key]; },
    } },
    tabs: { query: async () => [{ id: 1, url: json('../shared/example-page.json').url }],
      sendMessage: async (_id: number, message: any) => {
        messages.push(structuredClone(message));
        return { ok: true, data: message.type === 'EXTRACT_PAGE' ? json('../shared/example-page.json') : undefined };
      } },
    scripting: { executeScript: async () => [] },
  };
  const workerBrowser = { ...browser, runtime: { ...browser.runtime, sendMessage: (message: any) => send(message, workerSender) } };
  const cache = new Map<string, { exports: any }>();
  function load(file: string): any {
    const full = path.resolve(root, file);
    if (cache.has(full)) return cache.get(full)!.exports;
    if (full.endsWith('.json')) return JSON.parse(readFileSync(full, 'utf8'));
    const mod = { exports: {} };
    cache.set(full, mod);
    const source = readFileSync(full, 'utf8')
      .replaceAll('import.meta.env.WXT_API_URL', '"https://api.example.test"')
      .replaceAll('import.meta.env.DEV', 'false')
      .replaceAll('import.meta.env.WXT_USE_MOCK', JSON.stringify(settings.mock ? 'true' : 'false'));
    const code = ts.transpileModule(source, { fileName: full, compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
    } }).outputText;
    const localRequire = (id: string): any => {
      if (id === 'wxt/browser') return { browser };
      if (!id.startsWith('.') && !id.startsWith('@/')) return require(id);
      let target = id.startsWith('@/') ? path.resolve(root, id.slice(2)) : path.resolve(path.dirname(full), id);
      if (!path.extname(target)) target += existsSync(target + '.tsx') ? '.tsx' : '.ts';
      return load(target);
    };
    vm.runInNewContext(code, { module: mod, exports: mod.exports, require: localRequire, browser: workerBrowser,
      defineBackground: (fn: () => void) => fn, Headers, Response, AbortController, URL, URLSearchParams, Error,
      setTimeout, clearTimeout, fetch: async (url: string, init: RequestInit = {}) => {
        requests.push({ url, init });
        return settings.fetch ? settings.fetch(url, init, () => backend(url, init)) : backend(url, init);
      } }, { filename: full });
    return mod.exports;
  }
  load('entrypoints/background.ts').default();
  return { settings, sender, workerSender, stored, entries, requests, messages, send, load, text,
    storageReads: () => storageReads, optionsOpened: () => optionsOpened };
}

async function mount(h: ReturnType<typeof harness>) {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: h.sender.url });
  const values = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const previous = Object.fromEntries(Object.keys(values).map((key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  for (const [key, value] of Object.entries(values)) Object.defineProperty(globalThis, key, { configurable: true, value, writable: true });
  const { createRoot } = await import('react-dom/client');
  const App = h.load(`entrypoints/${h.settings.surface ?? 'options'}/App.tsx`).default;
  const reactRoot = createRoot(dom.window.document.getElementById('root')!);
  await act(async () => { reactRoot.render(React.createElement(React.StrictMode, null, React.createElement(App))); await tick(); });
  await act(async () => { await tick(); });
  const doc = dom.window.document;
  // jsdom has no object URLs or downloads: record what the page would save instead.
  const downloads: Array<{ name: string; type: string; text: Promise<string> }> = [];
  const blobs = new Map<string, Blob>();
  Object.assign(dom.window.URL, {
    createObjectURL(blob: Blob) { const url = `blob:test-${blobs.size}`; blobs.set(url, blob); return url; },
    revokeObjectURL(url: string) { blobs.delete(url); },
  });
  doc.addEventListener('click', (event) => {
    const link = event.target as HTMLAnchorElement;
    if (link.tagName !== 'A' || !link.hasAttribute('download')) return;
    event.preventDefault();
    const blob = blobs.get(link.href)!;
    assert.ok(blob, 'the download link should point to the export blob');
    downloads.push({ name: link.download, type: blob.type, text: new Promise((resolve, reject) => {
      const reader = new dom.window.FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = () => reject(reader.error);
      reader.readAsText(blob);
    }) });
  });
  return { doc, downloads,
    async click(key: string) {
      const button = [...doc.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent?.trim() === h.text(key));
      assert.ok(button, 'Missing button: ' + key);
      await act(async () => { button.click(); await tick(); });
    },
    async login() {
      await act(async () => {
        for (const [id, value] of [['account-email', credentials.email], ['account-password', credentials.password]]) {
          const input = doc.getElementById(id!) as HTMLInputElement;
          Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value')!.set!.call(input, value);
          input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
        }
        doc.querySelector('form')!.dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }));
        await tick();
      });
    },
    async close() {
      await act(async () => reactRoot.unmount()); dom.window.close();
      for (const key of Object.keys(values)) {
        if (previous[key]) Object.defineProperty(globalThis, key, previous[key]!);
        else Reflect.deleteProperty(globalThis, key);
      }
    },
  };
}

const actions = [
  { type: 'SAVE_ANALYSIS', analysisId: 'analysis-1' }, { type: 'LIST_SAVED_ANALYSES', cursor: null },
  { type: 'GET_SAVED_ANALYSIS', id: 'newest' }, { type: 'DELETE_SAVED_ANALYSIS', id: 'newest' },
];

test('authenticated saved requests use the agreed routes, bearer token and only the analysisId save payload', async () => {
  const h = harness({ signedIn: true });
  for (const message of actions) assert.equal((await h.send(message)).ok, true);
  assert.deepEqual(h.requests.map((request) => [new URL(request.url).pathname, request.init.method]), [
    ['/me/analyses', 'POST'], ['/me/analyses', 'GET'], ['/me/analyses/newest', 'GET'], ['/me/analyses/newest', 'DELETE'],
  ]);
  assert.deepEqual(JSON.parse(h.requests[0]!.init.body as string), { analysisId: 'analysis-1' });
  assert.equal(new URL(h.requests[1]!.url).search, '?limit=20');
  for (const request of h.requests) {
    assert.equal(new Headers(request.init.headers).get('Authorization') === `Bearer ${token}`, true);
    assert.equal(request.init.redirect, 'error');
  }
});

test('signed-out saved requests require sign-in and make no network call', async () => {
  const h = harness();
  for (const message of actions) assert.equal((await h.send(message)).code, 'savedSignInRequired');
  assert.equal(h.requests.length, 0);
});

test('saved messages reject content scripts, other extensions and URL lookalikes before reading the token', async () => {
  const h = harness({ signedIn: true });
  for (const sender of [
    { ...h.sender, url: 'https://example.test/' }, { ...h.sender, id: 'other-extension' },
    { ...h.sender, url: 'chrome-extension://test-extension/options.html.evil' },
    { ...h.sender, url: 'chrome-extension://test-extension/other.html' },
  ]) for (const message of actions) assert.equal((await h.send(message, sender)).code, 'authRequestNotAllowed');
  assert.equal(h.requests.length, 0);
  assert.equal(h.storageReads(), 0);
  assert.equal((await h.send({ type: 'GET_ME' }, { ...h.sender, url: h.sender.url + '?test=1#account' })).data.email, user.email);
});

test('the backend examples decode into the saved-pages view models', async () => {
  const list = json('../shared/example-saved-analysis-list.json');
  const detail = json('../shared/example-saved-analysis.json');
  const h = harness({ signedIn: true, entries: [entry(detail.entry.id, 13)], listPayload: list, detailPayload: detail });
  const page = await h.send(actions[1]);
  assert.equal(page.ok, true);
  const { analysisId: _listAnalysisId, ...summary } = list.items[0];
  assert.deepEqual(page.data, { items: [summary], nextCursor: null });
  const opened = await h.send({ type: 'GET_SAVED_ANALYSIS', id: detail.entry.id });
  assert.equal(opened.ok, true);
  const { analysisId: _entryAnalysisId, ...openedEntry } = detail.entry;
  assert.deepEqual(opened.data, { entry: openedEntry, analysis: detail.analysis });
});

for (const message of actions) {
  test(`${message.type}: protected 401 clears the session and notifies trusted views`, async () => {
    const h = harness({ signedIn: true, fetch: async () => response({}, 401) });
    assert.equal((await h.send(message)).code, 'authSessionExpired');
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(h.messages.some((item) => item.type === 'SESSION_CHANGED' && item.user === null && item.expired));
  });
}

for (const [message, status, code] of [
  [actions[0], 404, 'savedExpired'], [actions[1], 404, 'savedUnavailable'], [actions[2], 404, 'savedNotFound'],
  [actions[3], 404, 'savedNotFound'], [actions[0], 409, 'savedNotFinished'], [actions[0], 422, 'savedInvalidRequest'],
  [actions[1], 422, 'savedInvalidRequest'],
  [actions[0], 429, 'authRateLimited'], [actions[0], 503, 'authServerError'],
] as const) {
  test(`saved error ${status}: ${code} is localized without leaking backend details`, async () => {
    const h = harness({ signedIn: true, fetch: async () => response({ detail: 'private-backend-value' }, status) });
    const reply = await h.send(message);
    assert.equal(reply.code, code);
    assert.equal(reply.error, h.text(code));
    assert.equal(JSON.stringify(reply).includes('private-backend-value'), false);
    assert.equal(h.stored.sessionToken, token);
  });
}

test('saved IDs are encoded and invalid dot-segment IDs are refused', async () => {
  const item = entry('saved/with ?#', 10);
  const h = harness({ signedIn: true, entries: [item] });
  assert.equal((await h.send({ type: 'GET_SAVED_ANALYSIS', id: item.id })).ok, true);
  assert.ok(h.requests[0]!.url.endsWith('/' + encodeURIComponent(item.id)));
  for (const id of ['', '.', '..', '\n', 'x'.repeat(129)]) assert.equal((await h.send({ type: 'GET_SAVED_ANALYSIS', id })).code, 'savedInvalidRequest');
  assert.equal(h.requests.length, 1);
});

test('adapter output is validated and projected; extra private fields cannot reach the UI', async () => {
  const item = { ...entry('newest', 10), secret: token };
  const analysis = { ...json('../shared/mock-analysis.json'), secret: token };
  const h = harness({ signedIn: true, listPayload: { items: [item], nextCursor: null, token },
    detailPayload: { entry: item, analysis: analysis, token } });
  for (const message of actions.slice(1, 3)) {
    const reply = await h.send(message);
    assert.equal(reply.ok, true);
    assert.equal(JSON.stringify(reply).includes(token), false);
  }
  h.settings.listPayload = { items: [{ ...item, savedAt: 'invalid' }], nextCursor: null };
  assert.equal((await h.send(actions[1])).code, 'savedInvalidResponse');
  h.settings.detailPayload = { entry: item, analysis: { ...analysis, status: 'pending' } };
  assert.equal((await h.send(actions[2])).code, 'savedInvalidResponse');
});

test('saved private-seller results keep a null score and notices; results saved before notices still open', async () => {
  const item = entry('newest', 10);
  const analysis = json('../shared/mock-analysis.json');
  const privateSeller = { ...analysis, trust: { score: null, checks: analysis.trust.checks.slice(0, 1), notices: ['Private sale notice.'] } };
  const h = harness({ signedIn: true, detailPayload: { entry: item, analysis: privateSeller } });
  let reply = await h.send(actions[2]);
  assert.equal(reply.ok, true);
  assert.equal(reply.data.analysis.trust.score, null);
  assert.deepEqual(reply.data.analysis.trust.notices, ['Private sale notice.']);
  const { notices: _notices, ...beforeNotices } = analysis.trust;
  h.settings.detailPayload = { entry: item, analysis: { ...analysis, trust: beforeNotices } };
  reply = await h.send(actions[2]);
  assert.equal(reply.ok, true);
  assert.deepEqual(reply.data.analysis.trust.notices, []);
  h.settings.detailPayload = { entry: item, analysis: { ...analysis, trust: { ...analysis.trust, notices: [1] } } };
  assert.equal((await h.send(actions[2])).code, 'savedInvalidResponse');
});

test('a saved structured legal report is kept in its validated form, without extra fields', async () => {
  const analysis = json('../shared/mock-analysis.json');
  // Build on a report from before #99/#100, so each case controls the structured part.
  const legacy = { summary: analysis.legal.summary, citations: analysis.legal.citations };
  const cite = { law: 'OUG 34/2014', article: 'Art. 9', text: '[TEST] Article text.',
    link: 'https://legislatie.just.ro/Public/DetaliiDocumentAfis/269119' };
  const claim = { text: '[TEST] 14 days to withdraw.', appliesTo: 'trader', citations: [cite] };
  const structured = { sellerKind: 'trader', rights: { withdrawal: [claim], guarantee: [], complaints: [] },
    warnings: [], terms: { status: 'unreadable', clauses: [], incomplete: false }, incomplete: false };
  const saved = (legal: unknown) => ({ entry: entry('newest', 10), analysis: { ...analysis, legal } });
  const h = harness({ signedIn: true, detailPayload: saved({ ...legacy, ...structured, secret: token,
    rights: { ...structured.rights, withdrawal: [{ ...claim, secret: token }] } }) });
  let reply = await h.send(actions[2]);
  assert.equal(reply.ok, true);
  assert.deepEqual(reply.data.analysis.legal, { ...legacy, ...structured });
  assert.equal(JSON.stringify(reply).includes(token), false);
  // Invalid structured data keeps only the incomplete flag; a report from before #99/#100 is unchanged.
  h.settings.detailPayload = saved({ ...legacy, sellerKind: 'someone' });
  reply = await h.send(actions[2]);
  assert.deepEqual(reply.data.analysis.legal, { ...legacy, incomplete: true });
  h.settings.detailPayload = saved(legacy);
  reply = await h.send(actions[2]);
  assert.deepEqual(reply.data.analysis.legal, legacy);
});

test('the popup saves once, shows loading/success and preserves anonymous analysis and badges', async () => {
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const h = harness({ signedIn: true, surface: 'popup', fetch: async (url, init, next) =>
    new URL(url).pathname === '/me/analyses' && init.method === 'POST' ? pending : next() });
  const ui = await mount(h);
  try {
    const button = [...ui.doc.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent === h.text('savedSave'))!;
    await act(async () => { button.click(); button.click(); await tick(); });
    assert.equal(h.requests.filter((item) => item.init.method === 'POST' && new URL(item.url).pathname === '/me/analyses').length, 1);
    assert.ok(ui.doc.querySelector('.save-analysis .loading-icon'));
    assert.equal(button.disabled, true);
    await act(async () => { finish(response(null, 204)); await tick(); });
    assert.equal(button.textContent, h.text('savedSuccess'));
    assert.equal(button.disabled, true);
    assert.ok(ui.doc.querySelector('.save-analysis [role="status"]'));
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.ok(h.messages.some((item) => item.type === 'SHOW_BADGES'));
    const analyze = h.requests.find((item) => new URL(item.url).pathname === '/analyze')!;
    assert.equal(new Headers(analyze.init.headers).has('Authorization'), false);
    await ui.click('savedPagesTitle');
    assert.equal(h.optionsOpened(), 1);
  } finally { finish(response(null, 204)); await ui.close(); }
});

test('Save while signed out opens the existing login form and waits for an explicit save after login', async () => {
  const h = harness({ surface: 'popup' });
  const ui = await mount(h);
  try {
    await ui.click('savedSave');
    assert.ok(ui.doc.querySelector('#account-form'));
    assert.ok(ui.doc.querySelector('.save-analysis [role="alert"]')!.textContent!.includes(h.text('savedSignInPrompt')));
    assert.equal(h.messages.filter((item) => item.type === 'SAVE_ANALYSIS').length, 0);
    await ui.login();
    assert.ok(ui.doc.querySelector('.account-summary'));
    assert.equal(h.messages.filter((item) => item.type === 'SAVE_ANALYSIS').length, 0);
    await ui.click('savedSave');
    assert.equal(h.messages.filter((item) => item.type === 'SAVE_ANALYSIS').length, 1);
  } finally { await ui.close(); }
});

test('a save network failure keeps the session and can be retried', async () => {
  let fail = true;
  const h = harness({ signedIn: true, surface: 'popup', fetch: async (url, init, next) => {
    if (fail && new URL(url).pathname === '/me/analyses' && init.method === 'POST') throw new Error('private-diagnostic');
    return next();
  } });
  const ui = await mount(h);
  try {
    await ui.click('savedSave');
    assert.equal(ui.doc.querySelector('.save-analysis [role="alert"]')!.textContent, h.text('authNetworkError'));
    assert.equal(h.stored.sessionToken, token);
    fail = false;
    await ui.click('savedSave');
    assert.equal(ui.doc.querySelector('.save-analysis [role="status"]')!.textContent, h.text('savedSuccess'));
  } finally { await ui.close(); }
});

test('frontend mock results cannot pretend to save an analysis that never reached the backend', async () => {
  const h = harness({ signedIn: true, surface: 'popup', mock: true });
  const ui = await mount(h);
  try {
    const button = ui.doc.querySelector<HTMLButtonElement>('.save-analysis button')!;
    assert.equal(button.disabled, true);
    assert.ok(ui.doc.querySelector('.save-analysis')!.textContent!.includes(h.text('savedMockUnavailable')));
    assert.equal(h.requests.filter((item) => item.url.includes('/me/analyses')).length, 0);
  } finally { await ui.close(); }
});

test('Saved Pages lists newest first with metadata, available scores and next/previous pagination', async () => {
  const h = harness({ signedIn: true });
  h.entries[2]!.scores = { imageProbability: null, sellerScore: null, legalSources: null };
  const ui = await mount(h);
  try {
    assert.deepEqual([...ui.doc.querySelectorAll('.saved-card h2')].map((item) => item.textContent), ['Product newest', 'Product middle']);
    assert.equal(ui.doc.querySelector('.saved-card time')!.getAttribute('datetime'), entry('newest', 10).savedAt);
    assert.ok(ui.doc.querySelector('.saved-metadata')!.textContent!.includes('example.test'));
    assert.deepEqual([...ui.doc.querySelectorAll('.saved-card:first-child dd')].map((item) => item.textContent), ['87%', '40/100', '2']);
    await ui.click('savedNext');
    assert.equal(ui.doc.querySelector('.saved-card h2')!.textContent, 'Product oldest');
    assert.equal(ui.doc.querySelector('.saved-pagination span')!.textContent, h.text('savedPageNumber', '2'));
    assert.deepEqual([...ui.doc.querySelectorAll('.saved-card dd')].map((item) => item.textContent), ['N/A', 'N/A', 'N/A']);
    await ui.click('savedPrevious');
    assert.equal(ui.doc.querySelector('.saved-card h2')!.textContent, 'Product newest');
    assert.equal(h.messages.some((item) => item.type === 'ANALYZE'), false);
  } finally { await ui.close(); }
});

test('Saved Pages shows an empty state and requires login when signed out', async () => {
  for (const signedIn of [true, false]) {
    const h = harness({ signedIn, entries: [] });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.body.textContent!.includes(h.text(signedIn ? 'savedEmptyTitle' : 'savedSignInPrompt')));
      assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
      if (!signedIn) {
        assert.equal(h.requests.length, 0);
        await ui.click('authSignIn');
        assert.ok(ui.doc.querySelector('#account-form'));
      }
    } finally { await ui.close(); }
  }
});

test('list loading has a spinner and a failed list can be retried without displaying a false empty state', async () => {
  let finish!: (value: Response) => void;
  let pending = true;
  const wait = new Promise<Response>((resolve) => { finish = resolve; });
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => new URL(url).pathname === '/me/analyses' && pending ? wait : next() });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelector('main')!.getAttribute('aria-busy'), 'true');
    assert.ok(ui.doc.querySelector('main .loading-icon'));
    assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
    await act(async () => { finish(response({}, 503)); await tick(); });
    assert.ok(ui.doc.querySelector('main [role="alert"]')!.textContent!.includes(h.text('authServerError')));
    assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
    pending = false;
    await ui.click('tryAgain');
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
  } finally { finish(response({}, 503)); await ui.close(); }
});

test('a backend without saved pages shows an honest unavailable state rather than an empty list', async () => {
  const h = harness({ signedIn: true,
    fetch: async (url, _init, next) => new URL(url).pathname === '/me/analyses' ? response({}, 404) : next() });
  const ui = await mount(h);
  try {
    assert.ok(ui.doc.querySelector('main [role="alert"]')!.textContent!.includes(h.text('savedUnavailable')));
    assert.ok(ui.doc.querySelector('.saved-list') === null, '.saved-list should not be shown');
    assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
  } finally { await ui.close(); }
});

test('opening saved results reuses all result tabs and never extracts, analyses, polls or sends badges', async () => {
  const h = harness({ signedIn: true });
  const ui = await mount(h);
  try {
    await ui.click('savedOpen');
    assert.equal(ui.doc.querySelector('.saved-detail h2')!.textContent, 'Product newest');
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.deepEqual([...ui.doc.querySelectorAll('.image-probability')].map((item) => item.textContent), ['87%', '12%']);
    await ui.click('tabSeller');
    assert.equal(ui.doc.getElementById('result-panel-seller')!.hidden, false);
    const tab = ui.doc.getElementById('result-tab-seller')!;
    await act(async () => { tab.dispatchEvent(new ui.doc.defaultView!.KeyboardEvent('keydown', { key: 'End', bubbles: true, cancelable: true })); });
    assert.equal(ui.doc.getElementById('result-panel-legal')!.hidden, false);
    assert.ok(ui.doc.getElementById('result-panel-legal')!.textContent!.includes(json('../shared/mock-analysis.json').legal.rights.withdrawal[0].text));
    await ui.click('savedBack');
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    assert.equal(h.messages.some((item) => ['EXTRACT_PAGE', 'ANALYZE', 'GET_ANALYSIS', 'SHOW_BADGES'].includes(item.type)), false);
    assert.equal(h.requests.some((item) => new URL(item.url).pathname.startsWith('/analyze')), false);
  } finally { await ui.close(); }
});

test('missing saved results show a useful error without starting another analysis', async () => {
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => url.includes('/me/analyses/') ? response({}, 404) : next() });
  const ui = await mount(h);
  try {
    await ui.click('savedOpen');
    assert.ok(ui.doc.querySelector('main [role="alert"]')!.textContent!.includes(h.text('savedNotFound')));
    assert.ok(ui.doc.querySelector('.saved-detail') === null, '.saved-detail should not be shown');
    assert.equal(h.messages.some((item) => item.type === 'ANALYZE'), false);
  } finally { await ui.close(); }
});

test('deletion requires confirmation, supports cancel, refreshes the list and reaches the empty state', async () => {
  const h = harness({ signedIn: true, entries: [entry('only', 10)] });
  const ui = await mount(h);
  try {
    await ui.click('savedDelete');
    assert.ok(ui.doc.querySelector('.saved-confirmation'));
    assert.equal(h.requests.some((item) => item.init.method === 'DELETE'), false);
    await ui.click('savedCancel');
    assert.ok(ui.doc.querySelector('.saved-confirmation') === null, '.saved-confirmation should not be shown');
    await ui.click('savedDelete');
    await ui.click('savedConfirmDelete');
    assert.equal(h.requests.filter((item) => item.init.method === 'DELETE').length, 1);
    assert.equal(h.requests.filter((item) => new URL(item.url).pathname === '/me/analyses' && item.init.method === 'GET').length, 2);
    assert.ok(ui.doc.body.textContent!.includes(h.text('savedEmptyTitle')));
    assert.ok(ui.doc.body.textContent!.includes(h.text('savedDeleted')));
  } finally { await ui.close(); }
});

test('deleting the last item of a later page returns to the first page', async () => {
  const h = harness({ signedIn: true });
  const ui = await mount(h);
  try {
    await ui.click('savedNext');
    await ui.click('savedDelete');
    await ui.click('savedConfirmDelete');
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    assert.equal(ui.doc.querySelector('.saved-card h2')!.textContent, 'Product newest');
    assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
  } finally { await ui.close(); }
});

test('a failed delete retains the row and requires confirmation for a retry', async () => {
  let fail = true;
  const h = harness({ signedIn: true, fetch: async (_url, init, next) => init.method === 'DELETE' && fail ? response({}, 503) : next() });
  const ui = await mount(h);
  try {
    await ui.click('savedDelete'); await ui.click('savedConfirmDelete');
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    assert.ok(ui.doc.querySelector('main [role="alert"]'));
    fail = false;
    await ui.click('savedConfirmDelete');
    assert.ok(ui.doc.body.textContent!.includes(h.text('savedDeleted')));
  } finally { await ui.close(); }
});

test('a failed refresh after deleting a later-page item does not pretend the whole collection is empty', async () => {
  let deleted = false;
  const h = harness({ signedIn: true, fetch: async (url, init, next) => {
    if (init.method === 'DELETE') { const result = next(); deleted = true; return result; }
    if (deleted && url.includes('cursor=page-two')) throw new Error('offline');
    return next();
  } });
  const ui = await mount(h);
  try {
    await ui.click('savedNext'); await ui.click('savedDelete'); await ui.click('savedConfirmDelete');
    assert.ok(ui.doc.querySelector('main [role="alert"]'));
    assert.equal(ui.doc.body.textContent!.includes(h.text('savedEmptyTitle')), false);
    assert.ok(ui.doc.body.textContent!.includes(h.text('savedPageEmpty')));
    await ui.click('savedPrevious');
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
  } finally { await ui.close(); }
});

test('an account change discards an earlier in-flight list rather than showing another account\'s results', async () => {
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  let listRequests = 0;
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => {
    if (new URL(url).pathname !== '/me/analyses') return next();
    if (++listRequests === 1) return pending;
    return response({ items: [entry('new-account', 10)], nextCursor: null });
  } });
  const ui = await mount(h);
  try {
    await act(async () => {
      h.stored.sessionToken = 'second-account-session';
      await h.send({ type: 'SESSION_CHANGED', user: { id: 'user-2', email: 'other@example.ro' } }, h.workerSender);
      await tick();
    });
    assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
    await act(async () => { finish(response({ items: [entry('old-account', 1)], nextCursor: null })); await tick(); });
    assert.equal(ui.doc.querySelector('.saved-card h2')!.textContent, 'Product new-account');
    assert.equal(ui.doc.body.textContent!.includes('Product old-account'), false);
  } finally { finish(response({ items: [], nextCursor: null })); await ui.close(); }
});

for (const surface of ['popup', 'options'] as const) {
  test(`${surface}: expired saved-page authentication clears private UI and opens login`, async () => {
    const h = harness({ signedIn: true, surface, fetch: async (url, _init, next) => url.includes('/me/analyses') ? response({}, 401) : next() });
    const ui = await mount(h);
    try {
      if (surface === 'popup') await ui.click('savedSave');
      assert.equal(h.stored.sessionToken, undefined);
      assert.ok(ui.doc.querySelector('#account-form'));
      assert.ok(ui.doc.querySelector('.account-panel [role="alert"]')!.textContent!.includes(h.text('authSessionExpired')));
      assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
      if (surface === 'popup') assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    } finally { await ui.close(); }
  });
}

test('forged session notifications are ignored; a real background logout clears saved views', async () => {
  const h = harness({ signedIn: true });
  const ui = await mount(h);
  try {
    await act(async () => {
      await h.send({ type: 'SESSION_CHANGED', user: null }, { ...h.sender, url: 'https://example.test/', tab: { id: 2 } });
      await h.send({ type: 'SESSION_CHANGED', user: null }, h.sender);
    });
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    await act(async () => { await h.send({ type: 'LOG_OUT' }, { ...h.sender, url: 'chrome-extension://test-extension/popup.html' }); await tick(); });
    assert.ok(ui.doc.querySelector('.saved-list') === null, '.saved-list should not be shown');
    assert.ok(ui.doc.body.textContent!.includes(h.text('savedSignInPrompt')));
    assert.equal(h.stored.sessionToken, undefined);
  } finally { await ui.close(); }
});

for (const language of ['ro-RO', 'en-GB', 'fr-FR']) {
  test(`Saved Pages labels and dates use existing localization: ${language}`, async () => {
    const h = harness({ signedIn: true, language });
    const ui = await mount(h);
    try {
      assert.equal(ui.doc.querySelector('h1')!.textContent, language.startsWith('en') ? 'Saved pages' : 'Pagini salvate');
      assert.equal(ui.doc.querySelector('.saved-card h2')!.textContent, 'Product newest');
      const expected = new Date(entry('newest', 10).savedAt).toLocaleString(language.startsWith('en') ? 'en-GB' : 'ro-RO',
        { dateStyle: 'medium', timeStyle: 'short' });
      assert.equal(ui.doc.querySelector('time')!.textContent, expected);
    } finally { await ui.close(); }
  });
}

for (const language of ['ro-RO', 'en-GB']) {
  test(`signed-out Saved Pages has one account panel and supports registration, login and logout: ${language}`, async () => {
    const h = harness({ language, entries: [] });
    const ui = await mount(h);
    const signInActions = () => [...ui.doc.querySelectorAll<HTMLButtonElement>('button')]
      .filter((button) => button.textContent?.trim() === h.text('authSignIn'));
    try {
      assert.equal(ui.doc.querySelectorAll('.account-panel').length, 1);
      assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
      assert.equal(signInActions().length, 1);
      assert.ok(signInActions()[0]!.closest('.account-panel'));
      assert.equal(signInActions()[0]!.className, 'account-toggle');
      assert.equal([...ui.doc.querySelectorAll('p')].filter((item) => item.textContent === h.text('savedSignInPrompt')).length, 1);
      assert.equal(ui.doc.body.textContent!.includes(h.text('authAnonymousHint')), false);
      assert.equal(h.requests.length, 0);

      for (const action of ['signup', 'login']) {
        await ui.click('authSignIn');
        assert.ok(ui.doc.querySelector('#account-form'));
        // The form's submit action replaces the collapsed Sign In action.
        assert.equal(signInActions().length, 1);
        if (action === 'signup') await ui.click('authSwitchToSignup');
        assert.equal(ui.doc.querySelector('#account-password')!.getAttribute('autocomplete'),
          action === 'signup' ? 'new-password' : 'current-password');
        await ui.login();
        assert.ok(h.requests.some((request) => request.url.endsWith(`/auth/${action}`)));
        assert.ok(ui.doc.querySelector('.account-summary')!.textContent!.includes(user.email));
        assert.equal(signInActions().length, 0);
        assert.ok(ui.doc.body.textContent!.includes(h.text('savedEmptyTitle')));
        await ui.click('authSignOut');
        assert.equal(h.stored.sessionToken, undefined);
        assert.ok(ui.doc.querySelector('#account-form') === null, '#account-form should not be shown');
        assert.ok(ui.doc.querySelector('.saved-empty') === null, '.saved-empty should not be shown');
        assert.equal(signInActions().length, 1);
      }
    } finally { await ui.close(); }
  });

  for (const signedIn of [false, true]) {
    test(`the compact Saved Pages button sits inside the top account card and opens options: ${language}, signedIn=${signedIn}`, async () => {
      const h = harness({ language, signedIn, surface: 'popup' });
      const ui = await mount(h);
      try {
        const button = ui.doc.querySelector<HTMLButtonElement>('button.saved-pages-button')!;
        assert.ok(button);
        assert.equal(ui.doc.querySelectorAll('.saved-pages-button').length, 1);
        assert.equal(button.textContent, h.text('savedPagesTitle'));
        assert.equal(button.type, 'button');
        assert.equal(button.classList.contains('account-toggle'), false);
        assert.equal(button.classList.contains('button'), false);
        const account = ui.doc.querySelector('.account-panel-compact')!;
        assert.ok(account);
        assert.ok(ui.doc.querySelector('.popup-header')!.nextElementSibling === account, 'the account section should follow the header');
        assert.ok(account.nextElementSibling === ui.doc.querySelector('.popup-main'), 'the main section should follow the account section');
        assert.ok(account.querySelector('.account-heading')!.nextElementSibling === button, 'the saved pages button should follow the account heading');
        assert.ok(button.parentElement === account, 'the saved pages button should be inside the account section');
        assert.ok(ui.doc.querySelector('.popup-main')!.lastElementChild === ui.doc.querySelector('.popup-footer'), 'the footer should be last');
        assert.ok(ui.doc.querySelector('#account-form') === null, '#account-form should not be shown');
        button.focus();
        assert.ok(ui.doc.activeElement === button, 'the saved pages button should have focus');
        if (!signedIn) {
          const signIn = account.querySelector('button.account-toggle')!;
          assert.equal(signIn.textContent, h.text('authSignIn'));
          assert.equal(signIn.getAttribute('aria-expanded'), 'false');
          assert.ok(account.querySelector('.account-hint') === null, '.account-hint should not be shown');
          await ui.click('authSignIn');
          assert.ok(account.querySelector('#account-form'));
          assert.equal(signIn.getAttribute('aria-expanded'), 'true');
          await ui.click('authCloseForm');
          assert.ok(account.querySelector('#account-form') === null, '#account-form should not be shown');
        }
        await ui.click('savedPagesTitle');
        assert.equal(h.optionsOpened(), 1);
      } finally { await ui.close(); }
    });
  }
}

test('account export and deletion use GET /me/export and DELETE /me with the bearer token', async () => {
  const h = harness({ signedIn: true });
  const exported = await h.send(accountActions[0]);
  assert.equal(exported.ok, true);
  assert.deepEqual(exported.data, accountExport(h.entries));
  assert.equal(JSON.stringify(exported).includes(token), false);
  assert.equal((await h.send(accountActions[1])).ok, true);
  assert.deepEqual(h.requests.map((request) => [new URL(request.url).pathname, request.init.method]), [
    ['/me/export', 'GET'], ['/me', 'DELETE'],
  ]);
  for (const request of h.requests) {
    assert.equal(new Headers(request.init.headers).get('Authorization') === `Bearer ${token}`, true);
    assert.equal(request.init.redirect, 'error');
  }
  assert.equal(h.stored.sessionToken, undefined);
  assert.ok(h.messages.some((item) => item.type === 'SESSION_CHANGED' && item.user === null && !item.expired));
});

test('account export keeps only the documented fields and refuses a malformed reply', async () => {
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => new URL(url).pathname === '/me/export'
    ? response({ ...accountExport([]), token, user: { ...user, passwordHash: 'private' } }) : next() });
  const reply = await h.send(accountActions[0]);
  assert.deepEqual(reply.data, { exportedAt: '2026-12-16T10:00:00Z', user, savedAnalyses: [] });
  h.settings.fetch = async () => response({ exportedAt: '2026-12-16T10:00:00Z', user });
  assert.equal((await h.send(accountActions[0])).code, 'authInvalidResponse');
});

test('account messages need a session and a trusted extension page before any request', async () => {
  const h = harness();
  for (const message of accountActions) assert.equal((await h.send(message)).code, 'accountSignInRequired');
  h.stored.sessionToken = token;
  for (const sender of [{ ...h.sender, url: 'https://example.test/' }, { ...h.sender, id: 'other-extension' }]) {
    for (const message of accountActions) assert.equal((await h.send(message, sender)).code, 'authRequestNotAllowed');
  }
  assert.equal(h.requests.length, 0);
  assert.equal(h.stored.sessionToken, token);
});

for (const message of accountActions) {
  test(`${message.type}: 401 clears the session; network and server errors keep it`, async () => {
    const h = harness({ signedIn: true, fetch: async () => response({}, 401) });
    assert.equal((await h.send(message)).code, 'authSessionExpired');
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(h.messages.some((item) => item.type === 'SESSION_CHANGED' && item.user === null && item.expired));
    for (const [failure, code] of [['network', 'authNetworkError'], [503, 'authServerError']] as const) {
      const other = harness({ signedIn: true, fetch: async () => { if (failure === 'network') throw new Error('private-diagnostic'); return response({}, failure); } });
      const reply = await other.send(message);
      assert.equal(reply.code, code);
      assert.equal(JSON.stringify(reply).includes('private-diagnostic'), false);
      assert.equal(other.stored.sessionToken, token);
    }
  });
}

test('Export my data shows a busy state, then saves the JSON file from the options page', async () => {
  let finish!: () => void;
  const wait = new Promise<void>((resolve) => { finish = resolve; });
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => {
    if (new URL(url).pathname === '/me/export') await wait;
    return next();
  } });
  const ui = await mount(h);
  try {
    const before = new Date();
    await ui.click('accountExport');
    const button = [...ui.doc.querySelectorAll<HTMLButtonElement>('.account-data button')].find((item) => item.textContent === h.text('accountExport'))!;
    assert.equal(button.disabled, true);
    assert.equal(ui.doc.querySelector('.account-data')!.getAttribute('aria-busy'), 'true');
    assert.ok(ui.doc.querySelector('.account-data [role="status"]')!.textContent!.includes(h.text('accountExporting')));
    assert.equal(ui.doc.querySelector('.account-data .loading-icon') === null, false);
    await act(async () => { finish(); await tick(); });
    assert.equal(ui.downloads.length, 1);
    assert.ok([exportName(before), exportName(new Date())].includes(ui.downloads[0]!.name), 'unexpected file name ' + ui.downloads[0]!.name);
    assert.match(ui.downloads[0]!.name, /^constantae-export-\d{4}-\d{2}-\d{2}\.json$/);
    assert.equal(ui.downloads[0]!.type, 'application/json');
    assert.deepEqual(JSON.parse(await ui.downloads[0]!.text), accountExport(h.entries));
    assert.equal(ui.doc.querySelector('a[download]') === null, true);
    assert.equal(button.disabled, false);
    assert.ok(ui.doc.activeElement === button, 'focus should return to the export button');
    assert.ok(ui.doc.querySelector('.account-panel [role="status"]')!.textContent!.includes(h.text('accountExported')));
    assert.equal(h.stored.sessionToken, token);
    assert.equal(readFileSync(path.resolve(root, 'wxt.config.ts'), 'utf8').includes("'downloads'"), false);
  } finally { finish(); await ui.close(); }
});

test('Export my data after the session expired shows the signed-out state and saves nothing', async () => {
  const h = harness({ signedIn: true, fetch: async (url, _init, next) => new URL(url).pathname === '/me/export' ? response({}, 401) : next() });
  const ui = await mount(h);
  try {
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    await ui.click('accountExport');
    assert.equal(ui.downloads.length, 0);
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(ui.doc.querySelector('#account-form'));
    assert.ok(ui.doc.querySelector('.account-panel [role="alert"]')!.textContent!.includes(h.text('authSessionExpired')));
    assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
    assert.ok(ui.doc.querySelector('.account-data') === null, '.account-data should not be shown');
  } finally { await ui.close(); }
});

test('Delete my account needs the in-page confirmation; Cancel sends nothing', async () => {
  const h = harness({ signedIn: true });
  const ui = await mount(h);
  try {
    assert.ok(ui.doc.querySelector('.account-confirmation') === null, '.account-confirmation should not be shown yet');
    await ui.click('accountDelete');
    const confirmation = ui.doc.querySelector('.account-confirmation')!;
    assert.ok(confirmation, 'the confirmation should be shown');
    assert.ok(confirmation.textContent!.includes(h.text('accountDeleteWarning')));
    const cancel = [...confirmation.querySelectorAll('button')].find((item) => item.textContent === h.text('accountCancel'));
    assert.ok(ui.doc.activeElement === cancel, 'focus should move to Cancel');
    assert.equal(h.requests.some((item) => item.init.method === 'DELETE'), false);
    await ui.click('accountCancel');
    assert.ok(ui.doc.querySelector('.account-confirmation') === null, '.account-confirmation should be closed');
    const deleteButton = [...ui.doc.querySelectorAll('button')].find((item) => item.textContent === h.text('accountDelete'));
    assert.ok(ui.doc.activeElement === deleteButton, 'focus should return to Delete my account');
    assert.equal(deleteButton!.getAttribute('aria-expanded'), 'false');
    assert.equal(h.messages.some((item) => item.type === 'DELETE_ACCOUNT'), false);
    assert.equal(h.requests.some((item) => item.init.method === 'DELETE'), false);
    assert.equal(h.stored.sessionToken, token);
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
  } finally { await ui.close(); }
});

for (const language of ['ro-RO', 'en-GB']) {
  test(`deleting the account clears the session and saved pages and confirms it: ${language}`, async () => {
    const h = harness({ signedIn: true, language });
    const ui = await mount(h);
    try {
      assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
      await ui.click('accountDelete');
      await ui.click('accountConfirmDelete');
      assert.equal(h.requests.filter((item) => new URL(item.url).pathname === '/me' && item.init.method === 'DELETE').length, 1);
      assert.equal(h.stored.sessionToken, undefined);
      assert.ok(ui.doc.querySelector('.saved-list') === null, '.saved-list should not be shown');
      assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
      assert.ok(ui.doc.querySelector('.account-summary') === null, '.account-summary should not be shown');
      assert.ok(ui.doc.querySelector('.account-data') === null, '.account-data should not be shown');
      assert.equal(ui.doc.body.textContent!.includes(user.email), false);
      const notice = ui.doc.querySelector('.account-panel .account-notice')!;
      assert.equal(notice.textContent, h.text('accountDeleted'));
      assert.ok(ui.doc.activeElement === notice, 'focus should move to the confirmation');
      assert.ok(ui.doc.body.textContent!.includes(h.text('savedSignInPrompt')));
      assert.equal([...ui.doc.querySelectorAll('button')].some((item) => item.textContent === h.text('authSignIn')), true);
      // Nothing is loaded again for the deleted account.
      const requests = h.requests.length;
      await act(async () => { await tick(); });
      assert.equal(h.requests.length, requests);
    } finally { await ui.close(); }
  });
}

test('Delete my account after the session expired shows the signed-out state', async () => {
  const h = harness({ signedIn: true, fetch: async (url, init, next) => new URL(url).pathname === '/me' && init.method === 'DELETE' ? response({}, 401) : next() });
  const ui = await mount(h);
  try {
    await ui.click('accountDelete');
    await ui.click('accountConfirmDelete');
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(ui.doc.querySelector('#account-form'));
    assert.ok(ui.doc.querySelector('.account-panel [role="alert"]')!.textContent!.includes(h.text('authSessionExpired')));
    assert.ok(ui.doc.querySelector('.saved-card') === null, '.saved-card should not be shown');
    assert.ok(ui.doc.querySelector('.account-confirmation') === null, '.account-confirmation should not be shown');
    assert.equal(ui.doc.body.textContent!.includes(h.text('accountDeleted')), false);
  } finally { await ui.close(); }
});

test('network errors during export or deletion keep the account and can be retried', async () => {
  let offline = true;
  const h = harness({ signedIn: true, fetch: async (url, init, next) => {
    const pathname = new URL(url).pathname;
    if (offline && (pathname === '/me/export' || (pathname === '/me' && init.method === 'DELETE'))) throw new Error('private-diagnostic');
    return next();
  } });
  const ui = await mount(h);
  try {
    await ui.click('accountExport');
    assert.equal(ui.downloads.length, 0);
    assert.equal(ui.doc.querySelector('.account-data [role="alert"]')!.textContent, h.text('authNetworkError'));
    await ui.click('accountDelete');
    assert.ok(ui.doc.querySelector('.account-data [role="alert"]') === null, 'opening the confirmation clears the old error');
    await ui.click('accountConfirmDelete');
    assert.equal(ui.doc.querySelector('.account-data [role="alert"]')!.textContent, h.text('authNetworkError'));
    assert.equal(ui.doc.body.textContent!.includes('private-diagnostic'), false);
    assert.equal(h.stored.sessionToken, token);
    assert.ok(ui.doc.querySelector('.account-summary')!.textContent!.includes(user.email));
    assert.equal(ui.doc.querySelectorAll('.saved-card').length, 2);
    const confirmation = ui.doc.querySelector('.account-confirmation')!;
    assert.ok(confirmation, 'the confirmation stays open for a retry');
    const cancel = [...confirmation.querySelectorAll('button')].find((item) => item.textContent === h.text('accountCancel'));
    assert.ok(ui.doc.activeElement === cancel, 'focus should move back to Cancel');
    offline = false;
    await ui.click('accountConfirmDelete');
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(ui.doc.body.textContent!.includes(h.text('accountDeleted')));
  } finally { await ui.close(); }
});
