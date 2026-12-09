import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import test, { describe } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { detectReturnPolicy, extractCui, extractPage, parsePriceText } from '../lib/extract.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const qaPagesDir = path.resolve(__dirname, '../../qa/pages');

function loadDocument(relPath: string, url: string): Document {
  const filePath = path.join(qaPagesDir, relPath);
  const html = readFileSync(filePath, 'utf-8');
  const dom = new JSDOM(html, { url });
  return dom.window.document;
}

describe('OLX listing extraction', () => {
  test('extracts title, price, currency, and all photos for OLX phone listing', () => {
    const url = 'https://www.olx.ro/d/oferta/iphone-15-pro-max-256gb-titanium-sigilat-IDphone.html';
    const doc = loadDocument('olx-phone/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'olx');
    assert.equal(data.title, 'iPhone 15 Pro Max 256GB Titanium Sigilat');
    assert.equal(data.price, 4800);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 4);
    assert.ok(data.images[0]?.includes('phone-img1.jpg'));
    assert.ok(data.images[1]?.includes('phone-img2.jpg'));
    assert.ok(data.images[2]?.includes('phone-img3.jpg'));
    assert.ok(data.images[3]?.includes('phone-img4.jpg'));
  });

  test('extracts title, price in EUR, and all photos for OLX car listing', () => {
    const url = 'https://www.olx.ro/d/oferta/volkswagen-golf-7-2-0-tdi-dsg-highline-IDcar.html';
    const doc = loadDocument('olx-car/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'olx');
    assert.equal(data.title, 'Volkswagen Golf 7 2.0 TDI DSG Highline');
    assert.equal(data.price, 8500);
    assert.equal(data.currency, 'EUR');
    assert.equal(data.images.length, 3);
    assert.ok(data.images[0]?.includes('car-img1.jpg'));
    assert.ok(data.images[1]?.includes('car-img2.jpg'));
    assert.ok(data.images[2]?.includes('car-img3.jpg'));
  });

  test('extracts title via ad_title selector when og:title is missing, decimal price, and all photos for OLX furniture listing', () => {
    const url = 'https://www.olx.ro/d/oferta/canapea-extensibila-3-locuri-cu-lada-depozitare-IDfurniture.html';
    const doc = loadDocument('olx-furniture/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'olx');
    assert.equal(data.title, 'Canapea extensibila 3 locuri cu lada depozitare');
    assert.equal(data.price, 1250.5);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 3);
    assert.ok(data.images[0]?.includes('furniture-img1.jpg'));
    assert.ok(data.images[1]?.includes('furniture-img2.jpg'));
    assert.ok(data.images[2]?.includes('furniture-img3.jpg'));
  });

  test('extracts OLX listing properly when served from localhost during testing', () => {
    const url = 'http://localhost:8001/olx-phone/product.html';
    const doc = loadDocument('olx-phone/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'olx');
    assert.equal(data.title, 'iPhone 15 Pro Max 256GB Titanium Sigilat');
    assert.equal(data.price, 4800);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 4);
  });

  test('detects OLX listing from DOM even if served at root on localhost', () => {
    const url = 'http://localhost:8001/product.html';
    const doc = loadDocument('olx-phone/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'olx');
    assert.equal(data.title, 'iPhone 15 Pro Max 256GB Titanium Sigilat');
    assert.equal(data.price, 4800);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 4);
  });

  test('preserves generic JSON-LD extraction on standard e-commerce pages', () => {
    const url = 'http://localhost:8001/product.html';
    const doc = loadDocument('sample/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.title, 'iPhone 15 Pro, sigilat');
    assert.equal(data.price, 1200);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 2);
    assert.equal(data.legalLinks.sol, true);
    assert.equal(data.legalLinks.anpc, false);
  });
});

describe('eMAG product page extraction', () => {
  test('extracts title, price, currency, all gallery photos, and ANPC/SOL links for eMAG laptop', () => {
    const url = 'https://www.emag.ro/laptop-gaming-lenovo-legion-5-16irx9-IDlaptop/pd/EXAMP1/';
    const doc = loadDocument('emag-laptop/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'emag');
    assert.equal(data.title, 'Laptop Gaming Lenovo Legion 5 16IRX9 cu procesor Intel Core i7');
    assert.equal(data.price, 5499.99);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 4);
    assert.ok(data.images[0]?.includes('laptop-1.jpg'));
    assert.ok(data.images[1]?.includes('laptop-2.jpg'));
    assert.ok(data.images[2]?.includes('laptop-3.jpg'));
    assert.ok(data.images[3]?.includes('laptop-4.jpg'));
    assert.equal(data.legalLinks.anpc, true);
    assert.equal(data.legalLinks.sol, true);
  });

  test('extracts title, DOM price, currency, all photos, and ANPC-SAL/SOL links for eMAG TV', () => {
    const url = 'https://www.emag.ro/televizor-samsung-55du7172-4k-IDtv/pd/EXAMP2/';
    const doc = loadDocument('emag-tv/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'emag');
    assert.equal(data.title, 'Televizor Samsung LED 55DU7172, 138 cm, 4K Ultra HD');
    assert.equal(data.price, 2199);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 3);
    assert.ok(data.images[0]?.includes('tv-1.jpg'));
    assert.ok(data.images[1]?.includes('tv-2.jpg'));
    assert.ok(data.images[2]?.includes('tv-3.jpg'));
    assert.equal(data.legalLinks.anpc, true);
    assert.equal(data.legalLinks.sol, true);
  });

  test('extracts title via page-title selector when og:title is missing, sup decimal price, photos and links for eMAG shoes', () => {
    const url = 'https://www.emag.ro/pantofi-sport-puma-smash-v2-IDshoes/pd/EXAMP3/';
    const doc = loadDocument('emag-shoes/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'emag');
    assert.equal(data.title, 'Pantofi sport Puma Smash v2, Unisex, Negru');
    assert.equal(data.price, 189.5);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 3);
    assert.ok(data.images[0]?.includes('shoes-1.jpg'));
    assert.ok(data.images[1]?.includes('shoes-2.jpg'));
    assert.ok(data.images[2]?.includes('shoes-3.jpg'));
    assert.equal(data.legalLinks.anpc, true);
    assert.equal(data.legalLinks.sol, true);
  });

  test('detects eMAG page when served from localhost during testing', () => {
    const url = 'http://localhost:8001/emag-laptop/product.html';
    const doc = loadDocument('emag-laptop/product.html', url);
    const data = extractPage(doc, url);

    assert.equal(data.site, 'emag');
    assert.equal(data.title, 'Laptop Gaming Lenovo Legion 5 16IRX9 cu procesor Intel Core i7');
    assert.equal(data.price, 5499.99);
    assert.equal(data.currency, 'RON');
    assert.equal(data.images.length, 4);
    assert.equal(data.legalLinks.anpc, true);
    assert.equal(data.legalLinks.sol, true);
  });
});

describe('parsePriceText', () => {
  test('parses romanian formatted prices with thousands separator', () => {
    assert.deepEqual(parsePriceText('4.800 lei'), { price: 4800, currency: 'RON' });
    assert.deepEqual(parsePriceText('1.250,50 lei'), { price: 1250.5, currency: 'RON' });
    assert.deepEqual(parsePriceText('150 lei'), { price: 150, currency: 'RON' });
  });

  test('parses EUR and USD prices', () => {
    assert.deepEqual(parsePriceText('8.500 €'), { price: 8500, currency: 'EUR' });
    assert.deepEqual(parsePriceText('350 EUR'), { price: 350, currency: 'EUR' });
    assert.deepEqual(parsePriceText('$25'), { price: 25, currency: 'USD' });
  });

  test('parses gratuit / free items', () => {
    assert.deepEqual(parsePriceText('Gratuit'), { price: 0, currency: 'RON' });
  });
});

describe('extractCui', () => {
  test('extracts CUI with CUI prefix and optional RO', () => {
    assert.equal(extractCui('Detalii vanzator. CUI: RO14399840.'), 'RO14399840');
    assert.equal(extractCui('CUI: 14399840'), '14399840');
    assert.equal(extractCui('c.u.i. RO 14399840'), 'RO14399840');
  });

  test('extracts CUI with CIF prefix', () => {
    assert.equal(extractCui('Factura emisa de SC SRL, CIF: 18189442'), '18189442');
    assert.equal(extractCui('C.I.F. RO 18189442'), 'RO18189442');
  });

  test('extracts CUI with Cod fiscal prefix', () => {
    assert.equal(extractCui('Date fiscale - Cod fiscal: RO12345674'), 'RO12345674');
    assert.equal(extractCui('cod fiscal: 12345674'), '12345674');
  });

  test('extracts CUI with Cod unic de inregistrare prefix (with or without diacritics)', () => {
    assert.equal(extractCui('Cod unic de înregistrare: 98765432'), '98765432');
    assert.equal(extractCui('Cod unic de inregistrare: RO 98765432'), 'RO98765432');
  });

  test('returns null when no CUI is present', () => {
    assert.equal(extractCui('Telefon: 0722123456. Pret: 100 lei.'), null);
    assert.equal(extractCui(''), null);
  });
});

describe('Seller and CUI extraction from page snippets', () => {
  test('extracts individual person seller on OLX with no CUI', () => {
    const html = `
      <!doctype html>
      <html>
        <body>
          <h1 data-cy="ad_title">Bicicleta MTB</h1>
          <div data-testid="user-profile-link">
            <h4>Andrei Pop</h4>
            <p>Pe OLX din mai 2021</p>
          </div>
          <div data-testid="ad-price-container"><h3>500 lei</h3></div>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.olx.ro/d/oferta/bicicleta-ID123.html' });
    const data = extractPage(dom.window.document, 'https://www.olx.ro/d/oferta/bicicleta-ID123.html');

    assert.equal(data.seller.name, 'Andrei Pop');
    assert.equal(data.seller.cui, null);
  });

  test('extracts company seller and CUI on OLX', () => {
    const html = `
      <!doctype html>
      <html>
        <body>
          <h1 data-cy="ad_title">Canapea piele</h1>
          <div data-testid="user-profile-link">
            <h4>SC Mobilier Confort SRL</h4>
          </div>
          <div data-cy="ad_description">
            <p>Companie specializata. Emitem factura. CUI: RO14399840.</p>
          </div>
          <div data-testid="ad-price-container"><h3>1.500 lei</h3></div>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.olx.ro/d/oferta/canapea-ID456.html' });
    const data = extractPage(dom.window.document, 'https://www.olx.ro/d/oferta/canapea-ID456.html');

    assert.equal(data.seller.name, 'SC Mobilier Confort SRL');
    assert.equal(data.seller.cui, 'RO14399840');
  });

  test('extracts eMAG official seller from JSON-LD and CUI from page', () => {
    const html = `
      <!doctype html>
      <html>
        <head>
          <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@type": "Product",
              "name": "Televizor OLED",
              "offers": {
                "@type": "Offer",
                "price": "3999",
                "priceCurrency": "RON",
                "seller": {
                  "@type": "Organization",
                  "name": "eMAG"
                }
              }
            }
          </script>
        </head>
        <body>
          <h1 class="page-title">Televizor OLED</h1>
          <p class="product-new-price">3.999 Lei</p>
          <footer>
            <p>Dante International SA, Cod fiscal: RO14399840</p>
          </footer>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.emag.ro/tv-oled/pd/XYZ/' });
    const data = extractPage(dom.window.document, 'https://www.emag.ro/tv-oled/pd/XYZ/');

    assert.equal(data.seller.name, 'eMAG');
    assert.equal(data.seller.cui, 'RO14399840');
  });

  test('extracts eMAG marketplace seller from DOM vendor block and CUI', () => {
    const html = `
      <!doctype html>
      <html>
        <body>
          <h1 class="page-title">Placa video RTX 4070</h1>
          <p class="product-new-price">3.299 Lei</p>
          <div class="product-page">
            <p class="product-vendor-details">
              Vândut și livrat de: <a href="/magazin/pc-garage">PC Garage SRL</a>
            </p>
            <div class="seller-info">
              <span>Date identificare: Cod unic de înregistrare: 18189442</span>
            </div>
          </div>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.emag.ro/placa-video/pd/ABC/' });
    const data = extractPage(dom.window.document, 'https://www.emag.ro/placa-video/pd/ABC/');

    assert.equal(data.seller.name, 'PC Garage SRL');
    assert.equal(data.seller.cui, '18189442');
  });
});

describe('detectReturnPolicy', () => {
  test('detects return policy from link href containing retur', () => {
    const html = `<html><body><a href="https://shop.ro/politica-de-retur">Conditii</a></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), true);
  });

  test('detects return policy from link text mentioning retur', () => {
    const html = `<html><body><a href="https://shop.ro/info">Politica de retur</a></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), true);
  });

  test('detects return policy from legal text mentioning drept de retragere', () => {
    const html = `<html><body><p>Beneficiati de drept de retragere in 14 zile conform legii.</p></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), true);
  });

  test('detects return policy from legal text mentioning dreptul de retragere', () => {
    const html = `<html><body><footer>Dreptul de retragere este garantat.</footer></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), true);
  });

  test('detects return policy from promotional/benefit text mentioning retur gratuit', () => {
    const html = `<html><body><div class="benefits">Retur gratuit in 30 de zile</div></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), true);
  });

  test('returns false when no return policy is mentioned', () => {
    const html = `<html><body><h1>Vand ceas</h1><p>Stare impecabila, predare personala.</p></body></html>`;
    const doc = new JSDOM(html).window.document;
    assert.equal(detectReturnPolicy(doc), false);
  });

  test('a sentence that waives the right to return is not a return policy', () => {
    for (const text of [
      'Cumparatorul renunta expres la orice drept de retur, retragere sau garantie.',
      'Produsul NU este returnabil!',
      'Oferta fara retur.',
      'Cumparatorul renun\u021ba la dreptul de retur.',
      'Ofert\u0103 f\u0103r\u0103 retur.',
      'Nu se accepta retur.',
    ]) {
      const doc = new JSDOM(`<html><body><p>${text}</p></body></html>`).window.document;
      assert.equal(detectReturnPolicy(doc), false, text);
    }
  });

  test('a waiver does not hide a real return policy elsewhere on the page', () => {
    const html = `<html><body><p>Produsul NU este returnabil dupa 14 zile.</p><p>Retur gratuit in 14 zile.</p></body></html>`;
    assert.equal(detectReturnPolicy(new JSDOM(html).window.document), true);
  });

  test('suspicious-seller demo page has no return policy', () => {
    const url = 'http://localhost:8001/suspicious-seller/product.html';
    assert.equal(extractPage(loadDocument('suspicious-seller/product.html', url), url).hasReturnPolicy, false);
  });

  test('sets hasReturnPolicy correctly in extractPage for pages with return policy', () => {
    const html = `
      <html>
        <head><title>Telefon</title></head>
        <body>
          <h1 class="page-title">Telefon nou</h1>
          <p class="product-new-price">100 Lei</p>
          <a href="/retur">Politica de retur</a>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.emag.ro/telefon/pd/123/' });
    const data = extractPage(dom.window.document, 'https://www.emag.ro/telefon/pd/123/');
    assert.equal(data.hasReturnPolicy, true);
  });

  test('sets hasReturnPolicy to false in extractPage when missing', () => {
    const html = `
      <html>
        <head><title>Ceas</title></head>
        <body>
          <h1 data-cy="ad_title">Ceas vintage</h1>
          <div data-testid="ad-price-container"><h3>200 lei</h3></div>
        </body>
      </html>
    `;
    const dom = new JSDOM(html, { url: 'https://www.olx.ro/d/oferta/ceas-123.html' });
    const data = extractPage(dom.window.document, 'https://www.olx.ro/d/oferta/ceas-123.html');
    assert.equal(data.hasReturnPolicy, false);
  });
});

describe('return policy false positives (issue 92)', () => {
  test('links whose path or query only contain "retur" as part of another word are not a return policy', () => {
    for (const href of [
      'https://www.olx.ro/preturi/',
      'https://www.olx.ro/d/oferte/?returnUrl=%2Fcont',
      'https://www.olx.ro/login?return_to=/home',
      'https://www.olx.ro/d/preturi-auto/',
    ]) {
      const doc = new JSDOM('<html><body><a href="' + href + '">Link</a></body></html>').window.document;
      assert.equal(detectReturnPolicy(doc), false, href);
    }
  });

  test('links to return pages are still detected', () => {
    for (const href of ['/politica-de-retur', '/returns', '/retur', '/info/retragere.html', '/return-policy']) {
      const doc = new JSDOM('<html><body><a href="' + href + '">Info</a></body></html>').window.document;
      assert.equal(detectReturnPolicy(doc), true, href);
    }
  });

  test('a link whose text waives the right to return is not a return policy', () => {
    const doc = new JSDOM('<html><body><a href="/info">Fara retur</a></body></html>').window.document;
    assert.equal(detectReturnPolicy(doc), false);
  });
});

describe('CUI position and label (issue 92)', () => {
  test('a label glued to a word is not a CUI', () => {
    assert.equal(extractCui('oricui 20'), null);
    assert.equal(extractCui('Pretul este oricui 2000 lei'), null);
    assert.equal(extractCui('cui: 20'), '20');
  });

  test('the seller block wins over the page footer', () => {
    const html = '<html><body><h1 class="page-title">Placa</h1><p class="product-new-price">10 Lei</p>' +
      '<div class="seller-info">Cod unic de inregistrare: 18189442</div>' +
      '<footer>Dante International SA, CUI: RO14399840</footer></body></html>';
    const url = 'https://www.emag.ro/x/pd/1/';
    assert.equal(extractPage(new JSDOM(html, { url }).window.document, url).seller.cui, '18189442');
  });

  test('the page body wins over the footer when there is no seller block', () => {
    const html = '<html><body><p>Firma noastra, CUI 18189442</p><footer>CUI: RO14399840</footer></body></html>';
    const url = 'https://shop.ro/p';
    assert.equal(extractPage(new JSDOM(html, { url }).window.document, url).seller.cui, '18189442');
  });

  test('the footer is used when nothing else has a CUI', () => {
    const html = '<html><body><p>Produs</p><footer>CUI: RO14399840</footer></body></html>';
    const url = 'https://shop.ro/p';
    assert.equal(extractPage(new JSDOM(html, { url }).window.document, url).seller.cui, 'RO14399840');
  });
});

describe('ANPC SAL link (issue 92)', () => {
  test('reclamatiisal.anpc.ro is detected as the ANPC link and counts for sol', () => {
    const html = '<html><body><a href="https://reclamatiisal.anpc.ro/">ANPC - SAL</a></body></html>';
    const url = 'https://shop.ro/p';
    const data = extractPage(new JSDOM(html, { url }).window.document, url);
    assert.equal(data.legalLinks.anpc, true);
    assert.equal(data.legalLinks.sol, true);
  });
});
