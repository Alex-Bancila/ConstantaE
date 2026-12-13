import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import test, { describe } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { findAdapter, sellerTypeFromText } from '../lib/adapters.ts';
import { extractProduct } from '../lib/extract.ts';

// Marketplace adapters (issue 95). Every page in fixtures/marketplaces was saved from the real site
// (the address is in its first comment). Private sellers' names and profile ids were replaced.
// Snippet tests below cover cases no saved page has, such as a Vinted business flag.
const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures/marketplaces');

function load(name: string, url?: string) {
  const html = readFileSync(path.join(dir, `${name}.html`), 'utf-8');
  const address = url ?? /^<!-- Saved from (\S+)/.exec(html)?.[1];
  assert.ok(address, `${name}.html needs a "Saved from" comment or an explicit url`);
  return extractProduct(new JSDOM(html, { url: address }).window.document, address);
}

function snippet(html: string, url: string) {
  return extractProduct(new JSDOM(`<!doctype html><html><body>${html}</body></html>`, { url }).window.document, url);
}

describe('Lajumate (real page)', () => {
  const { page, isProductPage } = load('lajumate');

  test('product data comes out of the structured data, with LEI read as RON', () => {
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'lajumate');
    assert.ok(page.title?.startsWith('Samsung S25 Ultra 512GB'));
    assert.equal(page.price, 2000);
    assert.equal(page.currency, 'RON');
    assert.equal(page.images.length, 3);
  });

  test('seller name and a private seller from the "Persoana fizica" label; no CUI', () => {
    assert.equal(page.seller.name, 'Vanzator Test');
    assert.equal(page.sellerType, 'private');
    assert.equal(page.seller.cui, null);
  });
});

describe('Vinted (real page)', () => {
  const { page, isProductPage } = load('vinted');

  test('title, the price the buyer pays and every photo', () => {
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'vinted');
    assert.equal(page.title, 'Art collection puzzle');
    // The JSON-LD says 1500 HUF (the seller's currency); the page shows 22,07 RON.
    assert.equal(page.price, 22.07);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length >= 1);
    assert.ok(page.images.every((src) => src.startsWith('https://images')));
  });

  test('the member is a private seller and no CUI is taken from the platform', () => {
    assert.equal(page.seller.name, 'membru-test');
    assert.equal(page.sellerType, 'private');
    assert.equal(page.seller.cui, null);
  });

  test('a listing flagged as business is a business', () => {
    const html = readFileSync(path.join(dir, 'vinted.html'), 'utf-8').replace(
      '</body>',
      '<script>self.__next_f.push([1,"{\\"business\\":true}"])</script></body>',
    );
    const url = 'https://www.vinted.ro/items/1-test';
    const result = extractProduct(new JSDOM(html, { url }).window.document, url);
    assert.equal(result.page.sellerType, 'business');
  });
});

describe('Okazii (real pages)', () => {
  test('private person: "Tip vanzator: persoana fizica", and the platform CUI is not reported', () => {
    const { page, isProductPage } = load('okazii-private');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'okazii');
    assert.ok(page.title?.startsWith('Carte P. Zosin'));
    assert.equal(page.price, 59);
    assert.equal(page.currency, 'RON');
    assert.equal(page.images.length, 2);
    assert.equal(page.seller.name, 'vanzator_test');
    assert.equal(page.sellerType, 'private');
    // The page footer shows the CUI of Okazii's operator, not of the seller.
    assert.equal(page.seller.cui, null);
  });

  test('company: the legal name from the seller box and "Tip vanzator: companie"', () => {
    const { page } = load('okazii-company');
    assert.equal(page.price, 13.19);
    assert.equal(page.seller.name, 'AMFT GROUP SRL');
    assert.equal(page.sellerType, 'business');
    assert.equal(page.seller.cui, null);
  });
});

describe('Publi24 (real pages)', () => {
  test('a seller with no type on the page: name found, type left unknown', () => {
    const { page, isProductPage } = load('publi24-private');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'publi24');
    assert.equal(page.title, 'Bicicletă electrică');
    assert.equal(page.price, 1900);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length > 1, 'ImageObject images with contentUrl');
    assert.equal(page.seller.name, 'Vanzator Test');
    assert.equal(page.sellerType, null);
    assert.equal(page.seller.cui, null);
  });

  test('a seller whose name is a company ("SRL") is a business', () => {
    const { page } = load('publi24-company');
    assert.equal(page.price, 880);
    assert.equal(page.seller.name, 'Franck SRL');
    assert.equal(page.sellerType, 'business');
  });
});

describe('Altex and Flanco (real pages)', () => {
  test('Altex product sold by Altex: shop', () => {
    const { page, isProductPage } = load('altex-own');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'altex');
    assert.ok(page.title?.startsWith('Espressor automat DELONGHI'));
    assert.equal(page.price, 2199.9);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length > 1);
    assert.equal(page.seller.name, 'Altex');
    assert.equal(page.sellerType, 'shop');
  });

  test('Altex product "Vandut si livrat de" a partner: business, and the Altex footer CUI is not used', () => {
    const { page } = load('altex-partner');
    assert.equal(page.price, 27.39);
    assert.equal(page.seller.name, 'Editura Bookzone');
    assert.equal(page.sellerType, 'business');
    assert.equal(page.seller.cui, null);
  });

  test('Flanco: shop', () => {
    const { page, isProductPage } = load('flanco');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'flanco');
    assert.ok(page.title?.startsWith('Stylus Apple Pencil'));
    assert.equal(page.price, 493.99);
    assert.equal(page.currency, 'RON');
    assert.equal(page.sellerType, 'shop');
  });
});

describe('OLX (real pages)', () => {
  test('private person: the "Persoana fizica" chip', () => {
    const { page, isProductPage } = load('olx-private');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'olx');
    assert.equal(page.price, 510);
    assert.equal(page.seller.name, 'Vanzator Test');
    assert.equal(page.sellerType, 'private');
    assert.equal(page.seller.cui, null);
  });

  test('company: the "Firma" chip', () => {
    const { page } = load('olx-company');
    assert.equal(page.price, 2299);
    assert.equal(page.seller.name, 'Mobile Expert Solutions');
    assert.equal(page.sellerType, 'business');
  });
});
describe('eMAG (real page)', () => {
  test('sold and shipped by eMAG: shop, eMAG CUI, price and photos', () => {
    const { page, isProductPage } = load('emag');
    assert.equal(isProductPage, true);
    assert.equal(page.site, 'emag');
    assert.ok(page.title?.startsWith('Laptop Acer Aspire Lite'));
    assert.equal(page.price, 1549.99);
    assert.equal(page.currency, 'RON');
    assert.ok(page.images.length >= 1);
    assert.equal(page.seller.name, 'eMAG');
    assert.equal(page.sellerType, 'shop');
    assert.equal(page.seller.cui, '14399840');
  });
});

describe('sellerType on OLX and eMAG', () => {
  const olx = (card: string) =>
    snippet(
      `<h1 data-cy="ad_title">Bicicleta</h1><div data-testid="ad-price-container"><h3>500 lei</h3></div>${card}`,
      'https://www.olx.ro/d/oferta/bicicleta-ID1.html',
    ).page;

  test('OLX: a card with a private label is private', () => {
    const page = olx('<div data-testid="user-profile-link"><h4>Andrei Pop</h4><p>Persoană privată</p></div>');
    assert.equal(page.sellerType, 'private');
  });

  test('OLX: a person card with no label at all is unknown, not private', () => {
    assert.equal(olx('<div data-testid="user-profile-link"><h4>Andrei Pop</h4></div>').sellerType, null);
  });

  test('OLX: the chip in the ad details decides, even without a label in the card', () => {
    const chip = (text: string) =>
      olx(`<div data-testid="user-profile-link"><h4>Andrei Pop</h4></div><p><span>${text}</span></p>`).sellerType;
    assert.equal(chip('Persoana fizica'), 'private');
    assert.equal(chip('Firma'), 'business');
  });

  test('OLX: a company label, a company name or a CUI make it a business', () => {
    assert.equal(olx('<div data-testid="user-profile-link"><h4>Mobila Plus</h4><p>Firmă</p></div>').sellerType, 'business');
    assert.equal(olx('<div data-testid="user-profile-link"><h4>Mobila Plus SRL</h4></div>').sellerType, 'business');
    const withCui = olx('<div data-testid="user-profile-link"><h4>Mobila Plus</h4></div><p>CUI: RO14399840</p>');
    assert.equal(withCui.sellerType, 'business');
    assert.equal(withCui.seller.cui, 'RO14399840');
  });

  test('OLX: no seller card means unknown', () => {
    assert.equal(olx('').sellerType, null);
  });

  test('eMAG: sold by eMAG is a shop, a partner is a business, no seller is unknown', () => {
    const emag = (vendor: string) =>
      snippet(
        `<h1 class="page-title">Televizor</h1><p class="product-new-price">3.999 Lei</p>${vendor}`,
        'https://www.emag.ro/televizor/pd/XYZ/',
      ).page;
    assert.equal(emag('<p class="product-vendor-details">Vândut și livrat de: <a href="/magazin/emag">eMAG</a></p>').sellerType, 'shop');
    assert.equal(emag('<p class="product-vendor-details">Vândut de: <a href="/magazin/pc-garage">PC Garage SRL</a></p>').sellerType, 'business');
    assert.equal(emag('').sellerType, null);
  });
});

describe('QA demo pages (checked by qa/e2e/flow.mjs)', () => {
  const qa = path.resolve(dir, '../../../../qa/pages');
  const demo = (id: string) => {
    const html = readFileSync(path.join(qa, id, 'product.html'), 'utf-8');
    const url = `http://localhost:8001/${id}/product.html`;
    return extractProduct(new JSDOM(html, { url }).window.document, url).page;
  };

  test('the OLX-style private listing is private, so the backend drops the company checks', () => {
    assert.equal(demo('marketplace-individual').sellerType, 'private');
  });

  test('the eMAG-style shop is a shop and keeps the company CUI from its footer', () => {
    const page = demo('legitimate-shop');
    assert.equal(page.sellerType, 'shop');
    assert.equal(page.seller.cui, 'RO14399840');
  });

  test('pages on other hosts stay unknown', () => {
    for (const id of ['ai-photos', 'suspicious-seller', 'sample']) assert.equal(demo(id).sellerType, null, id);
  });
});

describe('what an adapter must not guess', () => {
  test('a site without an adapter keeps sellerType null', () => {
    const page = snippet(
      '<h1>Lampa</h1><div class="price">79 lei</div><p>Persoană fizică</p>',
      'https://shop.test/produs/1',
    ).page;
    assert.equal(page.sellerType, null);
  });

  test('a label that says both, or neither, is not a seller type', () => {
    assert.equal(sellerTypeFromText('Persoană fizică sau firmă'), null);
    assert.equal(sellerTypeFromText('Andrei Pop'), null);
  });

  test('Lajumate: a seller box without a label is unknown, not private', () => {
    const page = snippet(
      '<h1>Telefon</h1><div><p>Ion Popescu</p></div>',
      'https://lajumate.ro/ad/telefon-123',
    ).page;
    assert.equal(page.sellerType, null);
  });

  test('hosts match the domain and its subdomains, not look-alikes', () => {
    assert.equal(findAdapter('www.vinted.ro')?.id, 'vinted');
    assert.equal(findAdapter('lajumate.ro')?.id, 'lajumate');
    assert.equal(findAdapter('fake-lajumate.ro'), undefined);
    assert.equal(findAdapter('vinted.ro.evil.test'), undefined);
  });
});
