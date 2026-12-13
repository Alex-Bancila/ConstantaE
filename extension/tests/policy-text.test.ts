import assert from 'node:assert/strict';
import test, { describe } from 'node:test';
import { JSDOM } from 'jsdom';
import { fetchPolicyText, findPolicyLinks, MAX_POLICY_TEXT } from '../lib/extract.ts';

const SHOP = 'https://shop.ro/produs/telefon';

function page(body: string): Document {
  return new JSDOM(`<html><body>${body}</body></html>`, { url: SHOP }).window.document;
}

function html(text: string, type = 'text/html'): Response {
  return new Response(`<html><body><header>Meniu</header><main>${text}</main><script>x()</script></body></html>`, {
    headers: { 'content-type': type },
  });
}

describe('findPolicyLinks', () => {
  test('returns same-origin return and terms links, return first', () => {
    const doc = page(`
      <a href="/termeni-si-conditii">Termeni</a>
      <a href="/politica-de-retur">Retur</a>
      <a href="https://other.ro/politica-de-retur">Extern</a>
      <a href="/contact">Contact</a>`);
    assert.deepEqual(findPolicyLinks(doc), ['https://shop.ro/politica-de-retur', 'https://shop.ro/termeni-si-conditii']);
  });

  test('ignores duplicates, the current page and non-http links', () => {
    const doc = page(`
      <a href="/retur">Retur</a><a href="/retur#sus">Retur</a>
      <a href="${SHOP}#termeni">Termeni</a>
      <a href="mailto:retur@shop.ro">Retur</a>`);
    assert.deepEqual(findPolicyLinks(doc), ['https://shop.ro/retur']);
  });
});

describe('fetchPolicyText', () => {
  test('returns the readable text of the linked pages without page chrome', async () => {
    const doc = page('<a href="/retur">Politica de retur</a>');
    const text = await fetchPolicyText(doc, async () => html('Aveti 14 zile   pentru retur.'));
    assert.equal(text, 'Aveti 14 zile pentru retur.');
  });

  test('is null with no links, a failed fetch or a non-text response', async () => {
    assert.equal(await fetchPolicyText(page('<p>fara linkuri</p>'), async () => html('x')), null);
    const doc = page('<a href="/retur">Retur</a>');
    assert.equal(await fetchPolicyText(doc, async () => { throw new Error('blocked'); }), null);
    assert.equal(await fetchPolicyText(doc, async () => new Response('no', { status: 404 })), null);
    assert.equal(await fetchPolicyText(doc, async () => html('x', 'application/pdf')), null);
  });

  test('keeps a page that works when another one fails, and caps the length', async () => {
    const doc = page('<a href="/retur">Retur</a><a href="/termeni">Termeni</a>');
    const pages = async (url: string) => {
      if (url.endsWith('/retur')) throw new Error('down');
      return html('a'.repeat(MAX_POLICY_TEXT + 500));
    };
    assert.equal((await fetchPolicyText(doc, pages))?.length, MAX_POLICY_TEXT);
  });
});