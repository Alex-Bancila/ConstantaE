// An account from start to end, against the real backend (issue #107).
//
// Sign up, analyse a demo page, save it, find it in the list, open it, log out of a
// second session, delete the account; then the token no longer works and the saved
// page is gone. The backend must have a database (DATABASE_URL): accounts answer 503
// without one.
//
//   node --test qa/e2e/accounts.mjs
//
// Needs the backend (API_URL, default http://localhost:8000) and the demo pages served
// with `python -m http.server 8001 --directory qa/pages` (BASE_URL, default
// http://localhost:8001). Run `npm ci` in extension/ once first: the page is read with
// the extension's own extractPage, as in flow.mjs.

import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const extensionDir = path.resolve(here, '../../extension');
const apiUrl = (process.env.API_URL || 'http://localhost:8000').replace(/\/$/, '');
const baseUrl = (process.env.BASE_URL || 'http://localhost:8001').replace(/\/$/, '');

const { JSDOM } = createRequire(path.join(extensionDir, 'package.json'))('jsdom');
const { extractPage } = await import(pathToFileURL(path.join(extensionDir, 'lib/extract.ts')));

// A fresh account each run, so a rerun against the same database never collides.
const email = `e2e-${randomUUID()}@example.ro`;
const password = 'e2e correct horse battery';

async function call(method, route, { token, body } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(`${apiUrl}${route}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  // A password must never come back, whatever the answer.
  assert.ok(!text.includes(password), `${method} ${route} returned the password`);
  return { status: response.status, body: text ? JSON.parse(text) : null };
}

async function analyse(pageId, token) {
  const url = `${baseUrl}/${pageId}/product.html`;
  const html = await (await fetch(url)).text();
  const page = extractPage(new JSDOM(html, { url }).window.document, url);
  // Signed in, so the run counts against the account's /analyze limit, not the IP's.
  let { status, body: result } = await call('POST', '/analyze', { token, body: page });
  assert.equal(status, 200);
  // With ASYNC=true the first answer is "pending": poll like the popup does.
  for (let i = 0; result.status === 'pending' && i < 60; i++) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    result = (await call('GET', `/analyze/${result.analysisId}`)).body;
  }
  assert.equal(result.status, 'done');
  return { page, result };
}

test('sign up, analyse, save, open from the list, delete the account', async (t) => {
  let token;
  let userId;
  let page;
  let analysis;
  let entry;

  await t.test('sign up', async () => {
    const { status, body } = await call('POST', '/auth/signup', { body: { email, password } });
    assert.equal(status, 201, 'accounts need DATABASE_URL on the backend');
    assert.equal(body.user.email, email);
    assert.ok(body.token.length >= 43);
    token = body.token;
    userId = body.user.id;

    const me = await call('GET', '/me', { token });
    assert.equal(me.status, 200);
    assert.equal(me.body.id, userId);
  });

  await t.test('analyse a demo page', async () => {
    ({ page, result: analysis } = await analyse('legitimate-shop', token));
    assert.ok(analysis.analysisId);
  });

  await t.test('save it', async () => {
    const { status, body } = await call('POST', '/me/analyses', {
      token,
      body: { analysisId: analysis.analysisId },
    });
    assert.equal(status, 201);
    assert.equal(body.analysisId, analysis.analysisId);
    assert.equal(body.url, page.url);
    entry = body;
  });

  await t.test('find it in the list and open it', async () => {
    const list = await call('GET', '/me/analyses', { token });
    assert.equal(list.status, 200);
    assert.deepEqual(
      list.body.items.map((item) => item.id),
      [entry.id],
    );

    const opened = await call('GET', `/me/analyses/${entry.id}`, { token });
    assert.equal(opened.status, 200);
    assert.equal(opened.body.entry.id, entry.id);
    assert.deepEqual(opened.body.analysis, analysis);
  });

  await t.test('another account cannot open or delete it', async () => {
    const other = await call('POST', '/auth/signup', {
      body: { email: `e2e-${randomUUID()}@example.ro`, password },
    });
    assert.equal(other.status, 201);
    const otherToken = other.body.token;
    for (const method of ['GET', 'DELETE']) {
      const response = await call(method, `/me/analyses/${entry.id}`, { token: otherToken });
      assert.equal(response.status, 404, `${method} of another user's page`);
    }
    assert.deepEqual((await call('GET', '/me/analyses', { token: otherToken })).body.items, []);
    assert.equal((await call('DELETE', '/me', { token: otherToken })).status, 204);
  });

  await t.test('a logged-out token stops working', async () => {
    const second = await call('POST', '/auth/login', { body: { email, password } });
    assert.equal(second.status, 200);
    assert.equal((await call('POST', '/auth/logout', { token: second.body.token })).status, 204);
    assert.equal((await call('GET', '/me', { token: second.body.token })).status, 401);
    assert.equal((await call('GET', '/me', { token })).status, 200, 'only that session ended');
  });

  await t.test('the export holds the saved page', async () => {
    const exported = await call('GET', '/me/export', { token });
    assert.equal(exported.status, 200);
    assert.equal(exported.body.user.id, userId);
    assert.deepEqual(
      exported.body.savedAnalyses.map((item) => item.id),
      [entry.id],
    );
  });

  await t.test('delete the account', async () => {
    assert.equal((await call('DELETE', '/me', { token })).status, 204);
  });

  await t.test('the token no longer works', async () => {
    for (const [method, route] of [
      ['GET', '/me'],
      ['GET', '/me/export'],
      ['GET', '/me/analyses'],
      ['GET', `/me/analyses/${entry.id}`],
      ['DELETE', `/me/analyses/${entry.id}`],
      ['DELETE', '/me'],
    ]) {
      const response = await call(method, route, { token });
      assert.equal(response.status, 401, `${method} ${route}`);
    }
  });

  await t.test('the account and its saved page are gone', async () => {
    const refused = await call('POST', '/auth/login', { body: { email, password } });
    assert.equal(refused.status, 401);

    // The same email signs up as a new, empty account that cannot see the old page.
    const fresh = await call('POST', '/auth/signup', { body: { email, password } });
    assert.equal(fresh.status, 201);
    assert.notEqual(fresh.body.user.id, userId);
    const freshToken = fresh.body.token;
    assert.deepEqual((await call('GET', '/me/analyses', { token: freshToken })).body.items, []);
    const exported = await call('GET', '/me/export', { token: freshToken });
    assert.deepEqual(exported.body.savedAnalyses, []);
    const old = await call('GET', `/me/analyses/${entry.id}`, { token: freshToken });
    assert.equal(old.status, 404);

    assert.equal((await call('DELETE', '/me', { token: freshToken })).status, 204);
  });
});
