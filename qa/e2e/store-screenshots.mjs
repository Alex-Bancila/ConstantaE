// Store screenshots (#111): the built extension on a made-up shop, with a stand-in
// backend that returns qa/store/results.json. Writes 1280x800 images to docs/store.
// Steps and why the data is fake: qa/store/README.md.
//
//   (in extension/)  WXT_API_URL=http://magazin-exemplu.test:8090 npm run build
//   (in qa/e2e/)     node store-screenshots.mjs [en] [ro]
import { readFileSync, mkdirSync } from 'node:fs';
import { createServer } from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SHOP_DIR = path.join(ROOT, 'qa/store/shop');
const EXTENSION = path.join(ROOT, 'extension/.output/chrome-mv3');
const OUT = path.join(ROOT, 'docs/store');
const HOST = 'magazin-exemplu.test';
const PORT = 8090;
const SHOP = `http://${HOST}:${PORT}/`;
const results = JSON.parse(readFileSync(path.join(ROOT, 'qa/store/results.json'), 'utf8'));
const languages = process.argv.slice(2).length ? process.argv.slice(2) : ['en', 'ro'];

const manifest = JSON.parse(readFileSync(path.join(EXTENSION, 'manifest.json'), 'utf8'));
if (!manifest.host_permissions?.includes(`http://${HOST}/*`)) {
  console.error(`Build the extension first: WXT_API_URL=http://${HOST}:${PORT} npm run build (in extension/)`);
  process.exit(1);
}

function analysis(page) {
  const language = page.language === 'en' ? 'en' : 'ro';
  return {
    analysisId: 'store-screenshot',
    status: 'done',
    images: page.images.map((url, index) => {
      const score = results.imageScores[index % results.imageScores.length];
      return { url, aiProbability: score, signals: results.imageSignals.map((signal) => signal.replace('{score}', score.toFixed(2))) };
    }),
    trust: results[language].trust,
    legal: results[language].legal,
    photoSummary: results[language].photoSummary,
  };
}

// The shop's pages and the stand-in API share one origin, which the extension may call.
const types = { '.html': 'text/html; charset=utf-8', '.jpg': 'image/jpeg' };
const server = createServer((request, response) => {
  const url = new URL(request.url, SHOP);
  const send = (status, body, type = 'application/json') => {
    response.writeHead(status, { 'Content-Type': type, 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*' });
    response.end(typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body));
  };
  if (request.method === 'OPTIONS') return send(204, '');
  if (request.method === 'POST' && url.pathname === '/analyze') {
    let body = '';
    request.on('data', (chunk) => { body += chunk; });
    request.on('end', () => send(200, analysis(JSON.parse(body))));
    return;
  }
  if (url.pathname.startsWith('/analyze/')) return send(404, { detail: 'Not found' });
  if (url.pathname === '/me') return send(401, { detail: 'Not signed in' });
  const file = url.pathname === '/' ? 'index.html' : path.basename(url.pathname);
  const type = types[path.extname(file)];
  if (!type) return send(404, 'Not found', 'text/plain');
  try { send(200, readFileSync(path.join(SHOP_DIR, file)), type); } catch { send(404, 'Not found', 'text/plain'); }
});

async function capture(language) {
  const context = await chromium.launchPersistentContext('', {
    channel: 'chromium',
    executablePath: process.env.CHROME_PATH,
    locale: language,
    viewport: { width: 1280, height: 800 },
    args: [
      `--disable-extensions-except=${EXTENSION}`,
      `--load-extension=${EXTENSION}`,
      `--host-resolver-rules=MAP ${HOST} 127.0.0.1`,
      `--lang=${language}`,
    ],
  });
  try {
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent('serviceworker', { timeout: 15000 });
    const id = new URL(worker.url()).host;
    const shop = await context.newPage();
    await shop.goto(SHOP);

    // A popup opened as a tab would see itself as the current tab, so point it at the shop.
    const popup = await context.newPage();
    await popup.setViewportSize({ width: 390, height: 580 });
    await popup.addInitScript((url) => {
      const query = chrome.tabs.query.bind(chrome.tabs);
      chrome.tabs.query = () => query({ url: `${new URL(url).origin}/*` });
    }, SHOP);
    await popup.goto(`chrome-extension://${id}/popup.html`);
    await popup.locator('[role="tab"]').first().waitFor({ timeout: 30000 });
    await shop.locator('#constantae-badges').waitFor({ state: 'attached', timeout: 10000 });
    await shop.waitForTimeout(500);
    const background = await shop.screenshot();

    mkdirSync(OUT, { recursive: true });
    const tabs = ['images', 'seller', 'legal'];
    for (const [index, tab] of tabs.entries()) {
      await popup.locator(`#result-tab-${tab}`).click();
      await popup.evaluate(() => {
        const header = document.querySelector('.analysis-results');
        if (header) header.scrollIntoView({ block: 'start' });
        else window.scrollTo(0, 0);
      });
      await popup.waitForTimeout(300);
      const popupShot = await popup.screenshot();
      // The popup drawn the way the browser shows it: below the toolbar, at the right.
      const frame = await context.newPage();
      await frame.setViewportSize({ width: 1280, height: 800 });
      await frame.setContent(`<!doctype html><body style="margin:0;width:1280px;height:800px;overflow:hidden;
        background:url(data:image/png;base64,${background.toString('base64')}) 0 0/1280px 800px">
        <img src="data:image/png;base64,${popupShot.toString('base64')}" style="position:absolute;top:24px;right:24px;
        width:390px;border-radius:10px;box-shadow:0 12px 40px rgba(0,0,0,.28),0 0 0 1px rgba(0,0,0,.12)">`);
      const file = path.join(OUT, `${language}-${index + 1}-${tab}.png`);
      await frame.screenshot({ path: file });
      await frame.close();
      console.log(`wrote ${path.relative(ROOT, file)}`);
    }
  } finally {
    await context.close();
  }
}

// The 440x280 "small promo tile" the Chrome Web Store asks for.
const taglines = {
  en: 'Check the photos, the seller and your rights before you buy.',
  ro: 'Verifică pozele, vânzătorul și drepturile tale înainte să cumperi.',
};
async function promoTile(browser, language) {
  const icon = readFileSync(path.join(ROOT, 'extension/public/icon/128.png')).toString('base64');
  const page = await browser.newPage({ viewport: { width: 440, height: 280 } });
  await page.setContent(`<!doctype html><body style="margin:0;width:440px;height:280px;display:flex;align-items:center;
    gap:24px;padding:0 32px;box-sizing:border-box;background:#0d1117;color:#f0f3f6;font-family:system-ui,'Segoe UI',sans-serif">
    <img src="data:image/png;base64,${icon}" style="width:96px;height:96px;border-radius:20px;background:#fff;padding:8px">
    <div><div style="font-size:30px;font-weight:700;letter-spacing:-0.5px">ConstantaE</div>
    <div style="margin-top:8px;font-size:16px;line-height:1.4;color:#c9d1d9">${taglines[language]}</div></div>`);
  const file = path.join(OUT, `${language}-promo-440x280.png`);
  await page.screenshot({ path: file });
  await page.close();
  console.log(`wrote ${path.relative(ROOT, file)}`);
}

await new Promise((resolve) => server.listen(PORT, '127.0.0.1', resolve));
try {
  for (const language of languages) await capture(language);
} finally {
  server.close();
}
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
try {
  for (const language of languages) await promoTile(browser, language);
} finally {
  await browser.close();
}
