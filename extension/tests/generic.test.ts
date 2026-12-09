import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import test, { describe } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { extractProduct } from '../lib/extract.ts';

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures/generic');

function load(name: string, url = 'https://shop.test/produs/1') {
  const dom = new JSDOM(readFileSync(path.join(dir, name), 'utf-8'), { url });
  return extractProduct(dom.window.document, url);
}

describe('generic product extraction on shops without an adapter', () => {
  test('JSON-LD Product with a list of offers and protocol-relative images (Shopify style)', () => {
    const { page, isProductPage } = load('shopify-jsonld.html');
    assert.equal(page.title, 'Hanorac Oversize');
    assert.equal(page.price, 189);
    assert.equal(page.currency, 'RON');
    assert.deepEqual(page.images, ['https://cdn.shop.test/files/hanorac-1.jpg', 'https://cdn.shop.test/files/hanorac-2.jpg']);
    assert.equal(page.seller.name, 'Moda Store SRL');
    assert.equal(isProductPage, true);
  });

  test('JSON-LD Product inside @graph with a priceSpecification (WooCommerce style)', () => {
    const { page, isProductPage } = load('woocommerce-graph.html');
    assert.equal(page.title, 'Ceas Smart X2');
    assert.equal(page.price, 349.9);
    assert.equal(page.currency, 'RON');
    assert.deepEqual(page.images, ['https://gadget.test/wp-content/ceas.jpg']);
    assert.equal(page.seller.name, null);
    assert.equal(isProductPage, true);
  });

  test('schema.org microdata (Magento style)', () => {
    const { page, isProductPage } = load('magento-microdata.html');
    assert.equal(page.title, 'Aspirator Robot RX');
    assert.equal(page.price, 1299.99);
    assert.equal(page.currency, 'RON');
    assert.deepEqual(page.images, ['https://shop.test/media/aspirator.jpg']);
    assert.equal(page.seller.name, 'Casa Smart SRL');
    assert.equal(isProductPage, true);
  });

  test('microdata with text values and a seller given as plain text', () => {
    const { page } = load('microdata-relative-seller-text.html');
    assert.equal(page.title, 'Căști Wireless');
    assert.equal(page.price, 59.9);
    assert.equal(page.currency, 'EUR');
    assert.deepEqual(page.images, ['https://shop.test/produs/casti.jpg']);
    assert.equal(page.seller.name, 'Audio Hub');
  });

  test('Open Graph product:* tags (PrestaShop style)', () => {
    const { page, isProductPage } = load('prestashop-opengraph.html');
    assert.equal(page.title, 'Rucsac Trekking 40L');
    assert.equal(page.price, 259);
    assert.equal(page.currency, 'RON');
    assert.deepEqual(page.images, ['https://outdoor.test/img/rucsac.jpg']);
    assert.equal(isProductPage, true);
  });

  test('AggregateOffer with nested offers and an ImageObject', () => {
    const { page } = load('aggregate-offer.html');
    assert.equal(page.title, 'Bicicleta MTB 29');
    assert.equal(page.price, 1899);
    assert.equal(page.currency, 'RON');
    assert.deepEqual(page.images, ['https://bike.test/mtb.jpg']);
    assert.equal(page.seller.name, 'Bike Center');
  });

  test('page heuristics: lone h1, large image, the current price and a buy button', () => {
    const { page, isProductPage } = load('heuristics-only.html');
    assert.equal(page.title, 'Canapea Extensibilă Roma');
    assert.equal(page.price, 1899);
    assert.equal(page.currency, 'RON');
    assert.equal(page.seller.name, null);
    assert.equal(isProductPage, true);
  });

  test('fields that cannot be found are null, never guessed', () => {
    const { page } = load('price-without-currency.html');
    assert.equal(page.title, 'Lampa de birou');
    assert.equal(page.price, 79);
    assert.equal(page.currency, null);
    assert.deepEqual(page.images, []);
    assert.equal(page.seller.name, null);
    assert.equal(page.seller.cui, null);
  });
});

describe('does the page look like a product page', () => {
  test('a category page with several prices is not a product page and has no guessed price', () => {
    const { page, isProductPage } = load('category-page.html');
    assert.equal(isProductPage, false);
    assert.equal(page.title, null);
    assert.equal(page.price, null);
  });

  test('an article is not a product page', () => {
    const { page, isProductPage } = load('article-page.html');
    assert.equal(isProductPage, false);
    assert.equal(page.price, null);
  });

  test('an empty page is not a product page', () => {
    const dom = new JSDOM('<html><body></body></html>', { url: 'https://shop.test/' });
    const { page, isProductPage } = extractProduct(dom.window.document, 'https://shop.test/');
    assert.equal(isProductPage, false);
    assert.equal(page.title, null);
    assert.deepEqual(page.images, []);
  });

  test('the OLX and eMAG QA pages are product pages', () => {
    const qa = path.resolve(dir, '../../../../qa/pages');
    for (const [file, url] of [
      ['olx-phone/product.html', 'https://www.olx.ro/d/oferta/iphone-IDx.html'],
      ['emag-tv/product.html', 'https://www.emag.ro/televizor/pd/EXAMP2/'],
    ] as const) {
      const doc = new JSDOM(readFileSync(path.join(qa, file), 'utf-8'), { url }).window.document;
      assert.equal(extractProduct(doc, url).isProductPage, true, file);
    }
  });
});

describe('fixture coverage (add Ovidiu\'s saved pages to tests/fixtures/generic)', () => {
  test('at least 8 different generic pages are covered', () => {
    const product = readdirSync(dir).filter((f) => f.endsWith('.html') && !/category|article/.test(f));
    assert.ok(product.length >= 8, `only ${product.length} product pages`);
  });
});