import { t, type MessageKey } from '@/lib/i18n';

/**
 * Translate a backend image signal into the UI language for display.
 *
 * The backend (app/ai/vision) emits signals as canonical English strings: they are the
 * stable, machine-readable markers that its summary, caching (Redis keys by image URL)
 * and tests all rely on, so they must stay English on the wire. The popup is the only
 * place these strings are shown to a person (ImagesSection renders them under each
 * photo), so the Romanian/English wording lives here, next to the rest of the UI text.
 *
 * Signals that carry data (the AI tool name, a camera model, the number of other
 * listings) are matched with a pattern that pulls the data out and passes it to t() as a
 * substitution, so we never translate whole interpolated strings. The model-score signal
 * drops the model id tail, which is noise to a shopper. An unrecognised signal is shown
 * as-is, so a new backend signal is never hidden, only left untranslated until a key for
 * it is added here.
 */

// Signals with no variable part: exact string -> message key.
const STATIC_SIGNALS: Record<string, MessageKey> = {
  'C2PA content credentials indicate AI generation': 'signalC2paAi',
  'C2PA content credentials present': 'signalC2paPresent',
  'No camera EXIF data': 'signalNoCameraExif',
  '[MOCK] fake score': 'signalMockScore',
  'Photo does not match the listing title': 'signalListingMismatch',
  'Looks like a stock or catalogue photo': 'signalStockPhoto',
};

// Failure signals, sometimes followed by ": <technical detail>" that means nothing to a
// shopper: the prefix decides the message and the detail is dropped.
const FAILURE_SIGNALS: Array<[prefix: string, key: MessageKey]> = [
  ['Image download failed', 'signalDownloadFailed'],
  ['Invalid image data', 'signalInvalidImage'],
  ['Image analysis failed', 'signalAnalysisFailed'],
];

// Signals with a variable part: a pattern whose capture groups become t() substitutions.
const DYNAMIC_SIGNALS: Array<{ pattern: RegExp; key: MessageKey }> = [
  // "EXIF Software names AI tool (Midjourney)"
  { pattern: /^EXIF Software names AI tool \((.+)\)$/, key: 'signalExifAiSoftware' },
  // "Camera EXIF data present (Canon EOS 250D)"
  { pattern: /^Camera EXIF data present \((.+)\)$/, key: 'signalCameraExif' },
  // "Model score 0.73 (haywoodsloan/ai-image-detector-deploy)" -> keep the score, drop the id.
  { pattern: /^Model score (\d+(?:\.\d+)?)\b/, key: 'signalModelScore' },
];

// "This photo also appears in 3 other listings": the noun depends on the number.
const PHOTO_REUSE = /^This photo also appears in (\d+) other listings?$/;

/**
 * Message key for N other listings. Romanian puts "de" before numbers whose last two
 * digits are 20 or more (and before 100, 200, ...): "3 anunțuri", "25 de anunțuri".
 */
export function photoReuseKey(count: number): MessageKey {
  if (count === 1) return 'signalPhotoReuseOne';
  const lastTwo = count % 100;
  return lastTwo >= 20 || (count >= 100 && lastTwo === 0) ? 'signalPhotoReuseMany' : 'signalPhotoReuse';
}

/** Translate one signal for display. Unknown signals are returned unchanged. */
export function formatSignal(signal: string): string {
  const staticKey = STATIC_SIGNALS[signal];
  if (staticKey) return t(staticKey);

  for (const [prefix, key] of FAILURE_SIGNALS) {
    if (signal === prefix || signal.startsWith(`${prefix}:`)) return t(key);
  }

  const reuse = signal.match(PHOTO_REUSE);
  const count = reuse?.[1];
  if (count) return t(photoReuseKey(Number(count)), [count]);

  for (const { pattern, key } of DYNAMIC_SIGNALS) {
    const match = signal.match(pattern);
    if (match) return t(key, match.slice(1));
  }
  return signal;
}

/** Translate and join a photo's signals for the one-line display under the image. */
export function formatSignals(signals: string[], separator = ' · '): string {
  return signals.map(formatSignal).join(separator);
}
