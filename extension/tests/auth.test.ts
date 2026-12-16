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

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const json = (file: string) => JSON.parse(readFileSync(path.resolve(root, file), 'utf8'));
const catalogs = { ro: json('public/_locales/ro/messages.json'), en: json('public/_locales/en/messages.json') };
const user = { id: 'user-1', email: 'ana@example.ro' };
const authResponse = { token: 'test-session-value', expiresAt: '2099-01-01T00:00:00Z', user };
const credentials = { email: ' Ana@Example.ro ', password: 'a test password' };
const response = (data: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(data), { status });
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
// Compare page elements with assert.ok(a === b), never assert.equal(element, ...): when that
// fails, Node prints the element with React's whole component tree, which can use many GB.

// WXT modules need browser APIs and import.meta.env. Compile only to memory and
// exercise the actual API, message listeners and React components with those mocked.
function harness(options: {
  language?: string; token?: string; url?: string; dev?: boolean; mock?: boolean;
  fetch?: (url: string, init?: RequestInit) => Promise<Response>;
  storageFailure?: boolean;
  storageRemoveFailure?: boolean;
} = {}) {
  const locale = options.language?.startsWith('en') ? 'en' : 'ro';
  const stored: Record<string, unknown> = options.token ? { sessionToken: options.token } : {};
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  const messages: Array<{ type: string }> = [];
  let storageReads = 0;
  let accessLevel = '';
  type Listener = (message: unknown, sender: unknown, respond: (value: unknown) => void) => boolean | void;
  const listeners = new Set<Listener>();
  const sender = { id: 'test-extension', url: 'chrome-extension://test-extension/popup.html' };
  const catalog = catalogs[locale];
  function text(key: string, substitutions?: string | string[]) {
    const entry = catalog[key];
    if (!entry) throw new Error('Missing translation: ' + key);
    const values = Array.isArray(substitutions) ? substitutions : [substitutions];
    return entry.message.replace(/\$([a-z_]+)\$/gi, (_: string, name: string) =>
      entry.placeholders[name.toLowerCase()].content.replace(/\$(\d)/g,
        (_: string, index: string) => values[Number(index) - 1] ?? ''));
  }
  async function send(message: { type: string; [key: string]: unknown }, from = sender) {
    messages.push(message);
    return new Promise<any>((resolve) => {
      let pending = false;
      for (const listener of listeners) pending = listener(message, from, resolve) === true || pending;
      if (!pending) resolve(undefined);
    });
  }
  const browser = {
    i18n: { getUILanguage: () => options.language ?? 'ro-RO', getMessage: text },
    runtime: {
      id: sender.id,
      getURL: (file: string) => 'chrome-extension://test-extension/' + file.replace(/^\//, ''),
      onMessage: { addListener: (fn: Listener) => listeners.add(fn), removeListener: (fn: Listener) => listeners.delete(fn) },
      sendMessage: send,
    },
    storage: { local: {
      async setAccessLevel({ accessLevel: level }: { accessLevel: string }) {
        if (options.storageFailure) throw new Error('storage unavailable');
        accessLevel = level;
      },
      async get(key: string) { storageReads++; return { [key]: stored[key] }; },
      async set(value: Record<string, unknown>) {
        assert.equal(accessLevel, 'TRUSTED_CONTEXTS');
        Object.assign(stored, value);
      },
      async remove(key: string) {
        if (options.storageRemoveFailure) throw new Error('storage unavailable');
        delete stored[key];
      },
    } },
    tabs: {
      query: async () => [{ id: 1 }],
      sendMessage: async (_id: number, message: { type: string }) => {
        messages.push(message);
        return { ok: true, data: message.type === 'EXTRACT_PAGE' ? json('../shared/example-page.json') : undefined };
      },
    },
  };
  const workerBrowser = { ...browser, runtime: { ...browser.runtime,
    sendMessage: (message: { type: string }) => send(message, { ...sender, url: 'chrome-extension://test-extension/background.js' }),
  } };
  const cache = new Map<string, { exports: any }>();
  function load(file: string): any {
    const full = path.resolve(root, file);
    if (cache.has(full)) return cache.get(full)!.exports;
    if (full.endsWith('.json')) return JSON.parse(readFileSync(full, 'utf8'));
    const mod = { exports: {} };
    cache.set(full, mod);
    const source = readFileSync(full, 'utf8')
      .replaceAll('import.meta.env.WXT_API_URL', JSON.stringify(options.url ?? 'https://api.example.test'))
      .replaceAll('import.meta.env.WXT_USE_MOCK', JSON.stringify(options.mock ? 'true' : 'false'))
      .replaceAll('import.meta.env.DEV', JSON.stringify(options.dev ?? false));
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
      module: mod, exports: mod.exports, require: localRequire, browser: workerBrowser,
      defineBackground: (fn: () => void) => fn,
      fetch: async (url: string, init?: RequestInit) => {
        requests.push({ url, init });
        return options.fetch ? options.fetch(url, init) : response(authResponse);
      },
      Headers, Response, AbortController, URL, URLSearchParams, Error, setTimeout, clearTimeout,
    }, { filename: full });
    return mod.exports;
  }
  load('entrypoints/background.ts').default();
  return { send, load, text, stored, requests, messages, sender, reads: () => storageReads };
}

test('login stores only the token, normalizes email, and returns only public user fields', async () => {
  const h = harness({ fetch: async () => response({ ...authResponse, user: { ...user, token: 'extra', password: 'extra' } }) });
  const reply = await h.send({ type: 'LOG_IN', credentials });
  assert.equal(reply.ok, true);
  assert.equal(reply.data.email, user.email);
  assert.deepEqual(Object.keys(reply.data).sort(), ['email', 'id']);
  assert.deepEqual(Object.keys(h.stored), ['sessionToken']);
  assert.equal(h.stored.sessionToken === authResponse.token, true);
  assert.equal(h.requests[0]!.url, 'https://api.example.test/auth/login');
  assert.equal(JSON.parse(h.requests[0]!.init!.body as string).email, 'ana@example.ro');
  assert.equal(new Headers(h.requests[0]!.init!.headers).has('Authorization'), false);
  assert.equal(h.requests[0]!.init!.redirect, 'error');
  assert.equal(h.requests[0]!.init!.credentials, 'omit');
});

test('signup uses the proposed /auth/signup contract and persists its session', async () => {
  const h = harness({ fetch: async () => response(authResponse, 201) });
  assert.equal((await h.send({ type: 'SIGN_UP', credentials })).ok, true);
  assert.equal(h.requests[0]!.url.endsWith('/auth/signup'), true);
  assert.equal(typeof h.stored.sessionToken, 'string');
});

for (const [status, code, type] of [
  [401, 'authInvalidCredentials', 'LOG_IN'], [409, 'authEmailTaken', 'SIGN_UP'],
  [422, 'authInvalidInput', 'SIGN_UP'], [429, 'authRateLimited', 'LOG_IN'],
  [503, 'authServerError', 'LOG_IN'],
] as const) {
  test(`authentication ${status} maps to ${code} without clearing an existing session`, async () => {
    const h = harness({ token: 'existing-session', fetch: async () => response({ detail: credentials.password }, status) });
    const reply = await h.send({ type, credentials });
    assert.equal(reply.ok, false);
    assert.equal(reply.code, code);
    assert.equal(reply.error, h.text(code));
    assert.equal(JSON.stringify(reply).includes(credentials.password), false);
    assert.equal(h.stored.sessionToken === 'existing-session', true);
  });
}

test('GET_ME restores a saved session, including after a worker restart', async () => {
  const first = harness();
  await first.send({ type: 'LOG_IN', credentials });
  const token = first.stored.sessionToken as string;
  for (let restart = 0; restart < 2; restart++) {
    const h = harness({ token, fetch: async () => response({ ...user, createdAt: '2026-01-01T00:00:00Z' }) });
    const reply = await h.send({ type: 'GET_ME' });
    assert.equal(reply.data.email, user.email);
    assert.equal(h.requests[0]!.url.endsWith('/me'), true);
    assert.equal(new Headers(h.requests[0]!.init!.headers).get('Authorization') === `Bearer ${token}`, true);
    assert.equal(JSON.stringify(reply).includes(token), false);
  }
});

test('GET_ME without a saved session returns null and makes no HTTP request', async () => {
  const h = harness();
  const reply = await h.send({ type: 'GET_ME' });
  assert.equal(reply.ok, true);
  assert.equal(reply.data, null);
  assert.equal(h.requests.length, 0);
});

test('logout sends the saved bearer, accepts an empty 204, and removes the session', async () => {
  const h = harness({ token: 'saved-session', fetch: async () => response(null, 204) });
  const reply = await h.send({ type: 'LOG_OUT' });
  assert.equal(reply.ok, true);
  assert.equal(reply.data, null);
  assert.equal(h.requests[0]!.url.endsWith('/auth/logout'), true);
  assert.equal(h.requests[0]!.init!.method, 'POST');
  assert.equal(new Headers(h.requests[0]!.init!.headers).get('Authorization') === 'Bearer saved-session', true);
  assert.equal(h.stored.sessionToken, undefined);
  assert.equal((await h.send({ type: 'GET_ME' })).data, null);
});

test('GET_ME: a protected 401 clears the token and reports session expiration', async () => {
  const h = harness({ token: 'expired-session', fetch: async () => response({}, 401) });
  const reply = await h.send({ type: 'GET_ME' });
  assert.equal(reply.code, 'authSessionExpired');
  assert.equal(h.stored.sessionToken, undefined);
});

for (const failure of ['network', 401, 503] as const) {
  test(`logout clears the local session after backend failure: ${failure}`, async () => {
    const h = harness({ token: 'saved-session', fetch: async () => {
      if (failure === 'network') throw new Error('sensitive diagnostic');
      return response({}, failure);
    } });
    const reply = await h.send({ type: 'LOG_OUT' });
    assert.equal(reply.ok, true);
    assert.equal(reply.data, null);
    assert.equal(reply.code, undefined);
    assert.equal(h.stored.sessionToken, undefined);
    assert.equal((await h.send({ type: 'GET_ME' })).data, null);
    assert.equal(h.requests.length, 1);
  });

  test(`logout reports a storage error if local cleanup fails after ${failure}`, async () => {
    const h = harness({ token: 'saved-session', storageRemoveFailure: true, fetch: async () => {
      if (failure === 'network') throw new Error('sensitive diagnostic');
      return response({}, failure);
    } });
    const reply = await h.send({ type: 'LOG_OUT' });
    assert.equal(reply.ok, false);
    assert.equal(reply.code, 'authStorageError');
    assert.equal(reply.error, h.text('authStorageError'));
    assert.equal(h.stored.sessionToken, 'saved-session');
  });
}

test('logout without a saved session returns null and makes no HTTP request', async () => {
  const h = harness();
  const reply = await h.send({ type: 'LOG_OUT' });
  assert.equal(reply.ok, true);
  assert.equal(reply.data, null);
  assert.equal(h.requests.length, 0);
});

test('login and restore network failures are safe and do not erase the session', async () => {
  const h = harness({ token: 'saved-session', fetch: async () => { throw new Error('sensitive diagnostic'); } });
  for (const type of ['LOG_IN', 'GET_ME']) {
    const reply = await h.send({ type, credentials });
    assert.equal(reply.code, 'authNetworkError');
    assert.equal(reply.error, h.text('authNetworkError'));
    assert.equal(h.stored.sessionToken === 'saved-session', true);
  }
});

test('a pending restore finishes before a new login and cannot erase the new session', async () => {
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const h = harness({ token: 'old-session', fetch: async (url) => url.endsWith('/me') ? pending : response(authResponse) });
  const restore = h.send({ type: 'GET_ME' });
  const login = h.send({ type: 'LOG_IN', credentials });
  await tick();
  assert.equal(h.requests.length, 1);
  finish(response({}, 401));
  assert.equal((await restore).code, 'authSessionExpired');
  assert.equal((await login).ok, true);
  assert.equal(h.stored.sessionToken === authResponse.token, true);
});

test('invalid input and malformed auth responses never create a saved session', async () => {
  const h = harness({ fetch: async () => response({ user }) });
  assert.equal((await h.send({ type: 'SIGN_UP', credentials: { email: 'bad', password: 'short' } })).code, 'authInvalidEmail');
  assert.equal((await h.send({ type: 'SIGN_UP', credentials: { email: user.email, password: 'short' } })).code, 'authInvalidPassword');
  assert.equal(h.requests.length, 0);
  assert.equal((await h.send({ type: 'LOG_IN', credentials })).code, 'authInvalidResponse');
  assert.equal(h.stored.sessionToken, undefined);
});

test('only trusted extension pages can manage accounts; content scripts receive no session information', async () => {
  const h = harness({ token: 'saved-session' });
  for (const from of [
    { ...h.sender, url: 'https://www.emag.ro/product' },
    { ...h.sender, id: 'other-extension' },
  ]) {
    for (const type of ['GET_ME', 'LOG_IN', 'SIGN_UP', 'LOG_OUT']) {
      assert.equal((await h.send({ type, credentials }, from)).code, 'authRequestNotAllowed');
    }
  }
  assert.equal(h.requests.length, 0);
  assert.equal(h.reads(), 0);
});

for (const [url, allowed] of [
  ['https://api.example.test', true],
  ['http://localhost:8000', true], ['http://127.0.0.1:8000', true], ['http://[::1]:8000', true],
  ['http://api.example.test', false], ['http://localhost.evil.test', false],
  ['http://localhost.:8000', false], ['http://127.0.0.2:8000', false], ['http://[::2]:8000', false],
  ['http://api.example.test@localhost:8000', false], ['ftp://localhost', false],
] as const) {
  for (const dev of [true, false]) {
    test(`auth transport: ${url} in ${dev ? 'development' : 'production'}`, async () => {
      const h = harness({ url, dev });
      for (const type of ['LOG_IN', 'SIGN_UP']) {
        const reply = await h.send({ type, credentials });
        assert.equal(reply.ok, allowed);
        if (!allowed) {
          assert.equal(reply.code, 'authSecureConnectionRequired');
          assert.equal(h.requests.length, 0);
        }
      }
    });
  }
}

test('analysis stays anonymous even with a token, while account storage is unavailable, or in mock mode', async () => {
  const page = json('../shared/example-page.json');
  for (const settings of [{}, { token: 'saved-session' }, { storageFailure: true }, { mock: true }]) {
    const h = harness({ ...settings, fetch: async () => response(json('../shared/mock-analysis.json')) });
    const reply = await h.send({ type: 'ANALYZE', page });
    assert.equal(reply.ok, true);
    assert.equal(reply.data.status, 'done');
    if (!('mock' in settings)) {
      assert.equal((await h.send({ type: 'GET_ANALYSIS', analysisId: 'analysis-1' })).ok, true);
      assert.equal(h.requests.at(-1)!.url.endsWith('/analyze/analysis-1'), true);
    }
    assert.equal(h.reads(), 0);
    for (const request of h.requests) assert.equal(new Headers(request.init?.headers).has('Authorization'), false);
    if ('mock' in settings) assert.equal(h.requests.length, 0);
    if ('storageFailure' in settings) assert.equal((await h.send({ type: 'GET_ME' })).code, 'authStorageError');
  }
});

test('Romanian and English catalogs have matching complete keys and placeholders', () => {
  assert.deepEqual(Object.keys(catalogs.ro).sort(), Object.keys(catalogs.en).sort());
  for (const key of Object.keys(catalogs.ro)) {
    assert.ok(catalogs.ro[key].message);
    assert.ok(catalogs.en[key].message);
    assert.deepEqual(catalogs.ro[key].placeholders, catalogs.en[key].placeholders);
  }
});

test('Romanian text uses comma-below ș and ț, never the cedilla forms', () => {
  for (const [key, item] of Object.entries(catalogs.ro) as Array<[string, { message: string }]>) {
    assert.equal(/[şţŞŢ]/.test(item.message), false, 'Cedilla in ' + key);
  }
  assert.equal(catalogs.ro.accountConfirmDelete.message, 'Da, șterge contul și paginile salvate');
  assert.equal(catalogs.en.accountConfirmDelete.message, 'Yes, delete my account and saved pages');
});

async function mount(h: ReturnType<typeof harness>, app = false) {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: h.sender.url });
  const values = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const previous = Object.fromEntries(Object.keys(values).map((key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  for (const [key, value] of Object.entries(values)) Object.defineProperty(globalThis, key, { configurable: true, value, writable: true });
  const { createRoot } = await import('react-dom/client');
  const component = app ? h.load('entrypoints/popup/App.tsx').default : h.load('entrypoints/popup/AuthPanel.tsx').AuthPanel;
  const reactRoot = createRoot(dom.window.document.getElementById('root')!);
  await act(async () => { reactRoot.render(React.createElement(React.StrictMode, null, React.createElement(component))); await tick(); });
  const doc = dom.window.document;
  return {
    doc,
    async button(key: string) {
      const button = [...doc.querySelectorAll('button')].find((item) => item.textContent?.trim() === h.text(key));
      assert.ok(button, 'Missing button: ' + key);
      await act(async () => { button.click(); await tick(); });
    },
    async fill(email: string, password: string) {
      await act(async () => {
        for (const [id, value] of [['account-email', email], ['account-password', password]] as const) {
          const input = doc.getElementById(id) as HTMLInputElement;
          Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value')!.set!.call(input, value);
          input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
        }
      });
    },
    async submit() {
      await act(async () => {
        doc.querySelector('form')!.dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }));
        await tick();
      });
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

for (const language of ['ro-RO', 'en-GB', 'fr-FR']) {
  test(`account form supports login, signup, validation and logout in ${language}`, async () => {
    const h = harness({ language, fetch: async (url) => url.endsWith('/auth/logout') ? response(null, 204) : response(authResponse) });
    const ui = await mount(h);
    try {
      assert.ok(ui.doc.body.textContent!.includes(h.text('authAnonymousHint')));
      await ui.button('authSignIn');
      assert.equal(ui.doc.querySelector('label[for="account-email"]')!.textContent, h.text('authEmailLabel'));
      await ui.fill('bad', 'short');
      await ui.submit();
      assert.equal(ui.doc.querySelector('[role="alert"]')!.textContent, h.text('authInvalidEmail'));
      assert.equal(h.requests.length, 0);
      await ui.fill(user.email, credentials.password);
      await ui.submit();
      assert.ok(ui.doc.body.textContent!.includes(h.text('authSignedInAs', user.email)));
      assert.ok(ui.doc.querySelector('input[type="password"]') === null, 'input[type="password"] should not be shown');
      await ui.button('authSignOut');
      assert.ok(ui.doc.body.textContent!.includes(h.text('authSignedOut')));
      await ui.button('authSignIn');
      await ui.button('authSwitchToSignup');
      assert.equal(ui.doc.querySelector('input[type="password"]')!.getAttribute('autocomplete'), 'new-password');
      await ui.fill(user.email, credentials.password);
      await ui.submit();
      assert.equal(h.requests.at(-1)!.url.endsWith('/auth/signup'), true);
      assert.ok(ui.doc.body.textContent!.includes(user.email));
    } finally { await ui.close(); }
  });
}

test('wrong login and duplicate signup are shown safely in the form', async () => {
  const h = harness({ language: 'en-US', fetch: async (url) => response({}, url.endsWith('/auth/signup') ? 409 : 401) });
  const ui = await mount(h);
  try {
    await ui.button('authSignIn');
    await ui.fill(user.email, credentials.password);
    await ui.submit();
    assert.equal(ui.doc.querySelector('[role="alert"]')!.textContent, h.text('authInvalidCredentials'));
    assert.equal((ui.doc.getElementById('account-password') as HTMLInputElement).value, '');
    await ui.button('authSwitchToSignup');
    await ui.fill(user.email, credentials.password);
    await ui.submit();
    assert.equal(ui.doc.querySelector('[role="alert"]')!.textContent, h.text('authEmailTaken'));
  } finally { await ui.close(); }
});

for (const failure of ['network', 401, 'storage'] as const) {
  test(`logout UI preserves anonymous analysis and handles ${failure}`, async () => {
    const h = harness({ token: 'saved-session', language: 'en-US', url: 'http://localhost:8000',
      storageRemoveFailure: failure === 'storage', fetch: async (url) => {
        if (url.endsWith('/me')) return response(user);
        if (url.endsWith('/auth/logout')) {
          if (failure === 'network') throw new Error('sensitive diagnostic');
          return response(null, failure === 'storage' ? 204 : failure);
        }
        return response(json('../shared/mock-analysis.json'));
      } });
    const ui = await mount(h, true);
    try {
      await ui.button('authSignOut');
      const account = ui.doc.querySelector('.account-panel')!;
      if (failure === 'storage') {
        assert.equal(account.querySelector('[role="alert"]')!.textContent, h.text('authStorageError'));
        assert.ok(account.textContent!.includes(h.text('authSignedInAs', user.email)));
        assert.ok(account.querySelector('.account-notice') === null, '.account-notice should not be shown');
        assert.equal(h.stored.sessionToken, 'saved-session');
      } else {
        assert.ok(account.querySelector('[role="alert"]') === null, '[role="alert"] should not be shown');
        assert.ok(account.querySelector('form') === null, 'form should not be shown');
        assert.equal(account.querySelector('.account-notice')!.textContent, h.text('authSignedOut'));
        assert.equal(account.textContent!.includes(user.email), false);
        assert.equal(h.stored.sessionToken, undefined);
      }
      assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
      assert.ok(h.messages.some((message) => message.type === 'SHOW_BADGES'));
      const analyze = h.requests.find((item) => item.url.endsWith('/analyze'))!;
      assert.equal(new Headers(analyze.init!.headers).has('Authorization'), false);
    } finally { await ui.close(); }
  });
}

test('the compact account card follows the header and precedes product analysis', async () => {
  const h = harness({ fetch: async () => response(json('../shared/mock-analysis.json')) });
  const ui = await mount(h, true);
  try {
    const account = ui.doc.querySelector('.account-panel')!;
    assert.ok(account.classList.contains('account-panel-compact'));
    assert.ok(ui.doc.querySelector('.popup-header')!.nextElementSibling === account, 'the account panel should follow the header');
    assert.ok(account.nextElementSibling === ui.doc.querySelector('.popup-main'), '.popup-main should follow the account panel');
    for (const selector of ['.product-summary', '.analysis-results']) {
      const section = ui.doc.querySelector(selector)!;
      assert.ok(account.compareDocumentPosition(section) & ui.doc.defaultView!.Node.DOCUMENT_POSITION_FOLLOWING);
    }
    assert.ok(account.contains(ui.doc.querySelector('.saved-pages-button')));
    assert.equal(ui.doc.querySelector('.popup-main')!.lastElementChild?.className, 'popup-footer');
  } finally { await ui.close(); }
});

test('an expired saved session updates the UI and keeps anonymous analysis and all tabs available', async () => {
  const h = harness({ token: 'expired-session', language: 'ro-RO', fetch: async (url) =>
    url.endsWith('/me') ? response({}, 401) : response(json('../shared/mock-analysis.json')) });
  const ui = await mount(h, true);
  try {
    await act(async () => { await tick(); });
    assert.equal(h.stored.sessionToken, undefined);
    assert.ok(ui.doc.querySelector('.account-panel [role="alert"]')!.textContent!.includes(h.text('authSessionExpired')));
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    assert.ok(h.messages.some((message) => message.type === 'SHOW_BADGES'));
    const analyze = h.requests.find((item) => item.url.endsWith('/analyze'))!;
    assert.equal(new Headers(analyze.init!.headers).has('Authorization'), false);
  } finally { await ui.close(); }
});

test('a pending session restore shows a spinner while anonymous analysis remains usable', async () => {
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const h = harness({ token: 'saved-session', language: 'en-US', fetch: async (url) =>
    url.endsWith('/me') ? pending : response(json('../shared/mock-analysis.json')) });
  const ui = await mount(h, true);
  try {
    const account = ui.doc.querySelector('.account-panel')!;
    assert.equal(account.getAttribute('aria-busy'), 'true');
    assert.ok(account.querySelector('[role="status"]')!.textContent!.includes(h.text('authCheckingSession')));
    assert.ok(account.querySelector('.loading-icon svg'));
    assert.equal(ui.doc.querySelectorAll('[role="tab"]').length, 3);
    await act(async () => { finish(response(user)); await tick(); });
    assert.equal(account.getAttribute('aria-busy'), 'false');
    assert.ok(account.textContent!.includes(h.text('authSignedInAs', user.email)));
    assert.ok(account.querySelector('.loading-icon') === null, '.loading-icon should not be shown');
  } finally { finish(response(user)); await ui.close(); }
});

for (const [language, expected] of [['ro-RO', 'ro'], ['en-GB', 'en'], ['fr-FR', 'ro']] as const) {
  test(`backend requests ask for error details in the UI language: ${language}`, async () => {
    const page = { ...json('../shared/example-page.json'), language: expected };
    const h = harness({ language, fetch: async (url) =>
      url.endsWith('/analyze') ? response(json('../shared/mock-analysis.json')) : response(authResponse) });
    assert.equal((await h.send({ type: 'ANALYZE', page })).ok, true);
    assert.equal((await h.send({ type: 'LOG_IN', credentials })).ok, true);
    assert.equal(h.requests.length, 2);
    for (const request of h.requests) {
      assert.equal(new Headers(request.init!.headers).get('Accept-Language'), expected);
    }
    assert.equal(JSON.parse(h.requests[0]!.init!.body as string).language, expected);
  });
}
