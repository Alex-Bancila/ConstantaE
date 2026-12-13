import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import test, { describe } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { extractProduct } from '../lib/extract.ts';

// Real pages saved from shops without an adapter (issue 94). Each file starts with a comment
// holding its address and the day it was saved; scripts, styles and SVGs were removed, JSON-LD
// was kept. The expected values below are what the page itself shows.
const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures/generic/real');

function load(name: string) {
  const html = readFileSync(path.join(dir, `${name}.html`), 'utf-8');
  const url = /^<!-- Saved from (\S+)/.exec(html)?.[1];
  assert.ok(url, `${name}.html has no "Saved from" comment`);
  const doc = new JSDOM(html, { url }).window.document;
  return extractProduct(doc, url);
}

describe('real product pages from shops without an adapter (issue 94)', () => {
  test('ikea.com/ro: JSON-LD with the seller named', () => {
    const { page, isProductPage } = load('ikea');
    assert.ok(page.title?.startsWith('METOD / MAXIMERA'));
    assert.equal(page.price, 1914);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length >= 1);
    assert.equal(page.seller.name, 'IKEA');
    assert.equal(isProductPage, true);
  });

  test('dedeman.ro: microdata price, no seller named on the page', () => {
    const { page, isProductPage } = load('dedeman');
    assert.ok(page.title?.startsWith('Brad natural taiat'));
    assert.equal(page.price, 139);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length >= 1);
    assert.equal(page.seller.name, null);
    assert.equal(isProductPage, true);
  });

  test('evomag.ro: the product name, not the Brand name nested inside the microdata', () => {
    const { page, isProductPage } = load('evomag');
    assert.ok(page.title?.startsWith('Consola Lenovo Legion Go'), page.title ?? 'null');
    assert.equal(page.price, 6999.99);
    assert.equal(page.currency, 'RON');
    assert.equal(isProductPage, true);
  });

  test('cel.ro: JSON-LD in a list next to a BreadcrumbList', () => {
    const { page, isProductPage } = load('cel');
    assert.equal(page.title, 'Oala Sub Presiune Zilan ZLN-4627 5L Inox');
    assert.equal(page.price, 134);
    assert.equal(page.currency, 'RON');
    assert.equal(page.seller.name, null);
    assert.equal(isProductPage, true);
  });

  test('libris.ro: JSON-LD with the seller named and a decimal price', () => {
    const { page, isProductPage } = load('libris');
    assert.equal(page.title, 'Stonehenge. Cercul zilelor - Ken Follett');
    assert.equal(page.price, 95.2);
    assert.equal(page.currency, 'RON');
    assert.equal(page.seller.name, 'Libris.ro');
    assert.equal(isProductPage, true);
  });

  test('itgalaxy.ro: JSON-LD with several images', () => {
    const { page, isProductPage } = load('itgalaxy');
    assert.ok(page.title?.startsWith('Jucarie Procart'));
    assert.equal(page.price, 49.99);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length > 1);
    assert.equal(isProductPage, true);
  });

  test('magento2-demo.magebit.com: Open Graph and microdata, price in euro', () => {
    const { page, isProductPage } = load('magebit');
    assert.equal(page.title, 'Olivia 1/4 Zip Light Jacket');
    assert.equal(page.price, 77);
    assert.equal(page.currency, 'EUR');
    assert.ok(page.images.length >= 1);
    assert.equal(isProductPage, true);
  });

  test('woocommerce.com: JSON-LD with a seller that is only a reference', () => {
    const { page, isProductPage } = load('woocommerce');
    assert.equal(page.title, 'Automate Discounts');
    assert.equal(page.price, 79);
    assert.equal(page.currency, 'USD');
    assert.equal(page.seller.name, null, 'a seller given only as an @id is not guessed');
    assert.equal(isProductPage, true);
  });

  test('fashiondays.ro category page: one Product with 197 offers is a listing, not a product', () => {
    const { page, isProductPage } = load('fashiondays');
    assert.equal(isProductPage, false);
    assert.equal(page.price, null);
  });
});

describe('fixture coverage (issue 94)', () => {
  test('product pages come from at least 8 different sites', () => {
    const hosts = new Set<string>();
    for (const file of readdirSync(dir).filter((f) => f.endsWith('.html'))) {
      const html = readFileSync(path.join(dir, file), 'utf-8');
      const url = /^<!-- Saved from (\S+)/.exec(html)?.[1];
      if (url && load(file.replace(/\.html$/, '')).isProductPage) hosts.add(new URL(url).host);
    }
    assert.ok(hosts.size >= 8, `only ${hosts.size} sites: ${[...hosts].join(', ')}`);
  });
});