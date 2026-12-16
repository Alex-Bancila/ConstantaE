import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import * as ts from 'typescript';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const json = (file: string) => JSON.parse(readFileSync(path.resolve(root, file), 'utf8'));

// Load lib/signals.ts in a VM with a fake wxt/browser whose i18n.getMessage reads the
// real locale catalog, exactly as the extension would at runtime. Mirrors the harness in
// legal.test.ts but trimmed to a pure module with no React/DOM.
function harness(language: 'ro' | 'en') {
  const catalog = json(`public/_locales/${language}/messages.json`);
  function getMessage(key: string, substitutions?: string | string[]) {
    const item = catalog[key];
    assert.ok(item, 'Missing translation: ' + key);
    const values = Array.isArray(substitutions) ? substitutions : [substitutions];
    return item.message.replace(/\$([a-z_]+)\$/gi, (_: string, name: string) =>
      item.placeholders[name.toLowerCase()].content.replace(/\$(\d)/g,
        (_: string, index: string) => values[Number(index) - 1] ?? ''));
  }
  const browser = { i18n: { getUILanguage: () => (language === 'en' ? 'en-GB' : 'ro-RO'), getMessage } };
  const cache = new Map<string, { exports: any }>();
  function load(file: string): any {
    const full = path.resolve(root, file);
    if (cache.has(full)) return cache.get(full)!.exports;
    const mod = { exports: {} };
    cache.set(full, mod);
    const source = readFileSync(full, 'utf8');
    const code = ts.transpileModule(source, { fileName: full, compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true,
    } }).outputText;
    const localRequire = (id: string): any => {
      if (id === 'wxt/browser') return { browser };
      if (!id.startsWith('.') && !id.startsWith('@/')) return require(id);
      let next = id.startsWith('@/') ? path.resolve(root, id.slice(2)) : path.resolve(path.dirname(full), id);
      if (!path.extname(next)) next += existsSync(next + '.tsx') ? '.tsx' : '.ts';
      return load(next);
    };
    vm.runInNewContext(code, { module: mod, exports: mod.exports, require: localRequire },
      { filename: full });
    return mod.exports;
  }
  return load('lib/signals.ts') as typeof import('../lib/signals');
}

test('static signals are translated to Romanian', () => {
  const { formatSignal } = harness('ro');
  assert.equal(formatSignal('No camera EXIF data'), 'Fără date EXIF de cameră');
  assert.equal(formatSignal('Image download failed'), 'Imaginea nu a putut fi descărcată');
  assert.equal(formatSignal('Photo does not match the listing title'),
    'Fotografia nu corespunde titlului anunțului');
});

test('dynamic signals keep their data as a substitution', () => {
  const { formatSignal } = harness('ro');
  assert.equal(formatSignal('EXIF Software names AI tool (Midjourney)'),
    'Câmpul EXIF „Software” indică un instrument IA (Midjourney)');
  assert.equal(formatSignal('Camera EXIF data present (Canon EOS 250D)'),
    'Date EXIF de cameră prezente (Canon EOS 250D)');
  assert.equal(formatSignal('This photo also appears in 3 other listings'),
    'Această fotografie apare și în alte 3 anunțuri');
});

test('model-score signal keeps the score but drops the model id tail', () => {
  const { formatSignal } = harness('ro');
  assert.equal(
    formatSignal('Model score 0.73 (haywoodsloan/ai-image-detector-deploy)'),
    'Scor model: 0.73',
  );
});

test('English catalog renders the English wording', () => {
  const { formatSignal } = harness('en');
  assert.equal(formatSignal('No camera EXIF data'), 'No camera EXIF data');
  assert.equal(formatSignal('This photo also appears in 1 other listing'),
    'This photo also appears in 1 other listing');
  assert.equal(formatSignal('This photo also appears in 25 other listings'),
    'This photo also appears in 25 other listings');
});

test('the photo-reuse signal uses the right Romanian form for each number', () => {
  const { formatSignal } = harness('ro');
  const cases: Array<[number, string]> = [
    [1, 'Această fotografie apare și într-un alt anunț'],
    [2, 'Această fotografie apare și în alte 2 anunțuri'],
    [19, 'Această fotografie apare și în alte 19 anunțuri'],
    [20, 'Această fotografie apare și în alte 20 de anunțuri'],
    [101, 'Această fotografie apare și în alte 101 anunțuri'],
    [120, 'Această fotografie apare și în alte 120 de anunțuri'],
    [200, 'Această fotografie apare și în alte 200 de anunțuri'],
  ];
  for (const [count, expected] of cases) {
    const noun = count === 1 ? 'listing' : 'listings';
    assert.equal(formatSignal(`This photo also appears in ${count} other ${noun}`), expected);
  }
});

test('mock and failure signals are translated, without the technical detail', () => {
  const { formatSignal } = harness('ro');
  assert.equal(formatSignal('[MOCK] fake score'), '[MOCK] scor de test');
  assert.equal(formatSignal('Invalid image data'), 'Date de imagine nevalide');
  assert.equal(formatSignal('Invalid image data: cannot identify image file'), 'Date de imagine nevalide');
  assert.equal(formatSignal('Image analysis failed: RuntimeError'), 'Analiza imaginii a eșuat');
  assert.equal(formatSignal('Image download failed'), 'Imaginea nu a putut fi descărcată');
  assert.equal(formatSignal('Image download failedX'), 'Image download failedX');
});

test('an unknown signal is returned unchanged', () => {
  const { formatSignal } = harness('ro');
  assert.equal(formatSignal('Some brand new backend signal'), 'Some brand new backend signal');
});

test('formatSignals translates and joins with the default separator', () => {
  const { formatSignals } = harness('ro');
  assert.equal(
    formatSignals(['No camera EXIF data', 'Photo does not match the listing title']),
    'Fără date EXIF de cameră · Fotografia nu corespunde titlului anunțului',
  );
});
