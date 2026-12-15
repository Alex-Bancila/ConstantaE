import { adapterById, findAdapter, type SellerType, type SiteAdapter, spacedText } from './adapters.ts';
import type { PageData } from './types';

/**
 * Reads the product data from the current page (owner: Ștefana).
 *
 * Starts with sources many shops share: schema.org Product data in JSON-LD and
 * Open Graph meta tags, then falls back to site-specific selectors where the
 * generic data is missing.
 */
export function extractPage(doc: Document, url: string): PageData {
  return extractProduct(doc, url).page;
}

/** The extracted data plus whether the page looks like a product page at all. */
export interface Extraction {
  page: PageData;
  isProductPage: boolean;
}

/**
 * Same as `extractPage`, and also says whether this looks like a product page, so the popup
 * can tell "not a product page" from "a product page we could not read".
 *
 * Order of sources for every field: JSON-LD, microdata, Open Graph `product:*`, a
 * site-specific selector, then page heuristics. A field none of them can find is null.
 */
export function extractProduct(doc: Document, url: string): Extraction {
  const site = detectSite(url, doc);
  const adapter = adapterById(site);
  const product = findJsonLdProduct(doc);
  const offer = firstOffer(product?.offers);
  const micro = findMicrodataProduct(doc);
  const microOffer = micro ? itemprop(micro, 'offers')[0] : undefined;

  // 1. Title: JSON-LD -> microdata -> og:title -> site-specific selector -> a lone <h1>
  const title =
    asString(product?.name) ??
    microText(micro, 'name') ??
    meta(doc, 'og:title') ??
    (site === 'olx' ? olxTitle(doc) : site === 'emag' ? emagTitle(doc) : (adapter?.title?.(doc) ?? null)) ??
    loneHeading(doc);

  // 2. Price & currency: JSON-LD offer -> microdata -> Open Graph -> site-specific selector -> price element
  let price = toNumber(offer?.price ?? offer?.lowPrice ?? priceSpecification(offer)?.price);
  let currency = asString(offer?.priceCurrency) ?? asString(priceSpecification(offer)?.priceCurrency);

  if (price === null || currency === null) {
    const fromMicro = microPrice(microOffer ?? micro);
    if (price === null) price = fromMicro.price;
    if (currency === null) currency = fromMicro.currency;
  }
  if (price === null) price = toNumber(meta(doc, 'product:price:amount') ?? meta(doc, 'og:price:amount'));
  if (currency === null) currency = meta(doc, 'product:price:currency') ?? meta(doc, 'og:price:currency');

  if (price === null || currency === null) {
    if (site === 'olx') {
      const olx = olxPrice(doc);
      if (price === null) price = olx.price;
      if (currency === null) currency = olx.currency;
    } else if (site === 'emag') {
      const emag = emagPrice(doc);
      if (price === null) price = emag.price;
      if (currency === null) currency = emag.currency;
    }
  }
  // Some marketplaces show the buyer a price in another currency than the structured data (Vinted
  // lists the seller's own currency there), and the visible price is the one that gets paid.
  const shown = adapter?.priceText?.(doc);
  if (shown) {
    const visible = parsePriceText(shown);
    if (visible.price !== null && visible.currency !== null) {
      price = visible.price;
      currency = visible.currency;
    }
  }
  // Last resort: a price element on the page. Only used when nothing above found a price, so a
  // price never gets paired with a currency from somewhere else.
  if (price === null) {
    const guess = priceFromElements(doc);
    price = guess.price;
    currency = currency ?? guess.currency;
  }

  // 3. Images: generic JSON-LD image list (when multiple) -> site-specific gallery -> og:image / largeImages
  const jsonLdImages = unique([...imageUrls(product?.image), ...microImages(micro)]);
  let images: string[];
  if (jsonLdImages.length > 1) {
    images = jsonLdImages;
  } else if (site === 'olx') {
    const olxImgs = olxImages(doc);
    images = olxImgs.length > 0 ? olxImgs : unique([...jsonLdImages, ...optional(meta(doc, 'og:image'))]);
  } else if (site === 'emag') {
    const emagImgs = emagImages(doc);
    images = emagImgs.length > 0 ? emagImgs : unique([...jsonLdImages, ...optional(meta(doc, 'og:image'))]);
  } else {
    const siteImages = adapter?.images?.(doc) ?? [];
    images = siteImages.length > 0 ? siteImages : unique([...jsonLdImages, ...optional(meta(doc, 'og:image'))]);
  }

  if (images.length === 0) {
    images = largeImages(doc);
  }

  // 4. Seller: name (OLX person/company, eMAG vendor or a site adapter), CUI and the kind of seller
  let sellerName: string | null = null;
  if (site === 'olx') {
    sellerName = extractOlxSellerName(doc);
  } else if (site === 'emag') {
    sellerName = extractEmagSellerName(doc, offer);
  } else {
    sellerName = genericSellerName(offer, microOffer);
    if (adapter?.sellerName) sellerName = adapter.sellerName(doc, sellerName);
  }

  const sellerType = adapter ? adapterSellerType(adapter, doc, sellerName) : null;
  // The footer of a marketplace, or of a shop whose seller is someone else, describes the platform.
  const cui = adapter?.marketplace || sellerType === 'business' ? extractCuiOutsideFooter(doc) : extractPageCui(doc);

  const page: PageData = {
    url,
    site,
    sellerType,
    title,
    price,
    currency: normalizeCurrency(currency),
    images: images.map((src) => absolute(src, doc)),
    seller: { name: sellerName, cui },
    legalLinks: {
      anpc: hasLinkTo(doc, 'anpc.ro'),
      sol: hasLinkTo(doc, 'ec.europa.eu/consumers/odr') || hasLinkTo(doc, 'reclamatiisal.anpc.ro'),
    },
    hasReturnPolicy: detectReturnPolicy(doc),
  };

  // A category page can mark its whole list as one Product with an AggregateOffer of many
  // offers and no single price (or set og:type to product.group); that is a listing.
  // Structured data that says "product" is enough. Without it, a page needs a title, a price
  // with a currency, an image and a buy button, so a category page full of prices does not pass.
  const listing = price === null && offerCount(offer, microOffer) > 1;
  const structured =
    ((product !== undefined || micro !== undefined) && !listing) ||
    /^(?:og:)?product(?!\.group)/i.test(meta(doc, 'og:type') ?? '') ||
    meta(doc, 'product:price:amount') !== null;
  const hasAdapter = adapter !== undefined && title !== null && price !== null;
  const heuristic =
    title !== null && price !== null && currency !== null && images.length > 0 && hasBuyButton(doc);
  return { page, isProductPage: structured || hasAdapter || heuristic };
}

export function detectReturnPolicy(doc: Document): boolean {
  const returnRegex = /politica\s+de\s+retur|drept(?:ul)?\s+de\s+retragere|\bretur\b|returnar/i;

  // A sentence that takes the right away ("renunta la orice drept de retur", "nu este
  // returnabil") mentions returns, but it is the opposite of a return policy.
  const waiverRegex =
    /renun[t\u021b\u0163]\w*[^.!?]{0,80}\bretur|\bnu\s+(?:este|se)\s+returnabil|f[a\u0103]r[a\u0103]\s+(?:drept\s+de\s+)?retur|nu\s+se\s+accept[a\u0103]\s+retur/i;
  for (const link of doc.links) {
    const href = (link.href || link.getAttribute('href') || '').toLowerCase();
    const text = (link.textContent || '').trim();

    if (hrefIsReturnPage(href, doc.baseURI)) {
      return true;
    }
    if (returnRegex.test(text) && !waiverRegex.test(text)) {
      return true;
    }
  }

  const bodyText = (doc.body?.textContent ?? '')
    .split(/[.!?\n]+/)
    .filter((sentence) => !waiverRegex.test(sentence))
    .join('.');
  return returnRegex.test(bodyText);
}

/**
 * True when the link path (not the query string or host) has a return/withdrawal
 * segment: "/politica-de-retur" yes, "/preturi" and "?returnUrl=" no.
 */
function hrefIsReturnPage(href: string, base: string): boolean {
  let pathname: string;
  try {
    pathname = new URL(href, base || 'https://localhost/').pathname;
  } catch {
    pathname = href.split(/[?#]/)[0] ?? '';
  }
  return /(?:^|[/_-])(?:retur|returnare|returns?|retragere)(?:$|[/_.-])/i.test(pathname);
}

const CUI_LABEL =
  /\b(?:cod\s+unic\s+de\s+[i\u00ee]nregistrare|cod\s+fiscal|c\.?u\.?i\.?|c\.?i\.?f\.?)[:\s\-]+((?:RO\s*)?\d{2,10})\b/i;

export function extractCui(text: string): string | null {
  const match = text.match(CUI_LABEL);
  if (!match || !match[1]) return null;
  return match[1].replace(/\s+/g, '').toUpperCase();
}

const SELLER_BLOCKS = [
  '[data-testid="user-profile-link"]',
  '[data-cy="seller-card"]',
  '[data-testid="seller-card"]',
  '[data-testid="ad-contact-profile-card"]',
  '.product-vendor-details',
  '.seller-info',
  '[class*="vendor"]',
].join(', ');

/** Seller block first, then the page without its footer, then the footer (shop-wide company data). */
function extractPageCui(doc: Document): string | null {
  for (const block of doc.querySelectorAll(SELLER_BLOCKS)) {
    const cui = extractCui(block.textContent ?? '');
    if (cui) return cui;
  }
  if (!doc.body) return null;
  const rest = doc.body.cloneNode(true) as HTMLElement;
  const footers = [...doc.body.querySelectorAll('footer, [role="contentinfo"]')]
    .map((footer) => footer.textContent ?? '')
    .join('\n');
  for (const footer of rest.querySelectorAll('footer, [role="contentinfo"]')) footer.remove();
  return extractCui(rest.textContent ?? '') ?? extractCui(footers);
}

/** A CUI shown in the seller block or in the page body, but not the one in the footer. */
function extractCuiOutsideFooter(doc: Document): string | null {
  for (const block of doc.querySelectorAll(SELLER_BLOCKS)) {
    const cui = extractCui(spacedText(block));
    if (cui) return cui;
  }
  if (!doc.body) return null;
  const rest = doc.body.cloneNode(true) as HTMLElement;
  for (const footer of rest.querySelectorAll('footer, [role="contentinfo"], [class*="copyright" i], #footer, .footer')) footer.remove();
  return extractCui(spacedText(rest));
}

/**
 * Asks the site adapter what kind of seller this is. A CUI outside the footer means a company
 * even when the page has no label for it.
 */
function adapterSellerType(adapter: SiteAdapter, doc: Document, name: string | null): SellerType | null {
  return adapter.sellerType({
    doc,
    name,
    block: adapter.sellerBlock?.(doc) ?? null,
    cui: extractCuiOutsideFooter(doc),
  });
}

/** Some shops write the currency as "LEI" in structured data; the contract uses ISO codes. */
function normalizeCurrency(currency: string | null): string | null {
  return currency !== null && /^(?:lei|ron|rol)$/i.test(currency.trim()) ? 'RON' : currency;
}

function extractOlxSellerName(doc: Document): string | null {
  const userCard = doc.querySelector<HTMLElement>(
    '[data-testid="user-profile-link"], [data-cy="seller-card"], [data-testid="seller-card"], [data-testid="ad-contact-profile-card"]',
  );
  if (userCard) {
    const heading = userCard.querySelector<HTMLElement>('h1, h2, h3, h4, h5, [class*="name"]');
    const name = (heading?.textContent || userCard.textContent)?.trim();
    if (name) return name;
  }
  const userLink = doc.querySelector<HTMLElement>('a[href*="/d/user/"], a[href*="/oferte/user/"]');
  return userLink?.textContent?.trim() || null;
}

function extractEmagSellerName(doc: Document, offer?: JsonObject): string | null {
  const sellerObj = offer?.seller;
  if (isObject(sellerObj) && isString(sellerObj.name)) {
    return sellerObj.name.trim();
  }

  const vendorLink = doc.querySelector<HTMLElement>(
    '.product-vendor-details a, [data-test="seller-name"], .seller-name, a[href*="/magazin/"], a[href*="/seller/"]',
  );
  if (vendorLink?.textContent?.trim()) {
    return vendorLink.textContent.trim();
  }

  const vendorEl = doc.querySelector<HTMLElement>('.product-vendor-details, [class*="vendor"]');
  if (vendorEl?.textContent) {
    const match = vendorEl.textContent.match(/v[aâ]ndut\s+(?:[sș]i\s+livrat\s+)?de[:\s]+([^,\n<]+)/i);
    if (match && match[1]) {
      return match[1].trim();
    }
  }

  return null;
}

function emagTitle(doc: Document): string | null {
  const element = doc.querySelector<HTMLElement>('h1.page-title, [class*="page-title"], h1');
  const text = element?.textContent?.trim();
  return text || null;
}

function emagPrice(doc: Document): { price: number | null; currency: string | null } {
  const element = doc.querySelector<HTMLElement>('.product-new-price, [data-test="product-price"]');
  if (!element) return { price: null, currency: null };

  const sup = element.querySelector('sup');
  if (sup && sup.textContent) {
    const decimals = sup.textContent.trim();
    const clone = element.cloneNode(true) as HTMLElement;
    clone.querySelector('sup')?.remove();
    const mainText = clone.textContent?.trim() ?? '';
    return parsePriceText(`${mainText.replace(/lei/i, '')},${decimals} Lei`);
  }
  return parsePriceText(element.textContent ?? '');
}

function emagImages(doc: Document): string[] {
  const selectors = [
    '.product-gallery a.product-gallery-image',
    '.product-gallery-thumbnails a',
    '.product-gallery-thumbnails img',
    '.product-gallery img',
    '[data-ph-element="gallery"] img',
  ].join(', ');

  const elements = doc.querySelectorAll<HTMLElement>(selectors);
  const urls: string[] = [];

  for (const el of elements) {
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') {
      const href = el.getAttribute('href') || (el as HTMLAnchorElement).href;
      if (href && /\.(jpe?g|png|webp|avif)/i.test(href)) {
        urls.push(href);
      }
    } else if (tag === 'img') {
      const src =
        el.getAttribute('src') ||
        (el as HTMLImageElement).currentSrc ||
        (el as HTMLImageElement).src ||
        el.getAttribute('data-src');
      if (src && !src.startsWith('data:image/svg')) {
        urls.push(src);
      }
    }
  }

  return unique(urls);
}

function olxTitle(doc: Document): string | null {
  const element = doc.querySelector<HTMLElement>(
    '[data-cy="ad_title"], [data-testid="ad-title"], [data-testid="ad_title"]',
  );
  const text = element?.textContent?.trim();
  return text || null;
}

function olxPrice(doc: Document): { price: number | null; currency: string | null } {
  const element = doc.querySelector<HTMLElement>(
    '[data-testid="ad-price-container"], [data-cy="ad_price"], [data-testid="ad-price"]',
  );
  if (!element) return { price: null, currency: null };
  return parsePriceText(element.textContent ?? '');
}

export function parsePriceText(raw: string): { price: number | null; currency: string | null } {
  const trimmed = raw.trim();
  if (!trimmed) return { price: null, currency: null };

  let currency: string | null = null;
  const lower = trimmed.toLowerCase();
  if (/(\blei\b|\bron\b)/i.test(lower)) {
    currency = 'RON';
  } else if (/(\beur\b|\beuro\b|€)/i.test(lower)) {
    currency = 'EUR';
  } else if (/(\busd\b|\$)/i.test(lower)) {
    currency = 'USD';
  }

  if (/gratuit/i.test(lower)) {
    return { price: 0, currency: currency ?? 'RON' };
  }

  const match = trimmed.match(/([\d\s.,]+)/);
  if (!match || !match[1]) return { price: null, currency };

  let numStr = match[1].trim().replace(/\s+/g, '');

  if (numStr.includes('.') && numStr.includes(',')) {
    numStr = numStr.replace(/\./g, '').replace(',', '.');
  } else if (numStr.includes(',')) {
    const parts = numStr.split(',');
    if (parts.length > 2 || (parts.length === 2 && parts[1]?.length === 3)) {
      numStr = numStr.replace(/,/g, '');
    } else {
      numStr = numStr.replace(',', '.');
    }
  } else if (numStr.includes('.')) {
    const parts = numStr.split('.');
    if (parts.length > 2 || (parts.length === 2 && parts[1]?.length === 3)) {
      numStr = numStr.replace(/\./g, '');
    }
  }

  const price = Number.parseFloat(numStr);
  return {
    price: Number.isFinite(price) ? price : null,
    currency,
  };
}

function olxImages(doc: Document): string[] {
  const elements = doc.querySelectorAll<HTMLImageElement>(
    [
      '[data-testid="swiper-image-wrapper"] img',
      'div[data-cy="adPhotos-swiperSlide"] img',
      'div[data-testid="gallery-image"] img',
      'div[data-cy="adPageGallery"] img',
      '.swiper-slide img',
      '[data-testid="ad-photo"] img',
    ].join(', '),
  );

  const urls: string[] = [];
  for (const img of elements) {
    const src =
      img.getAttribute('src') ||
      img.currentSrc ||
      img.src ||
      img.getAttribute('data-src');
    if (src && !src.startsWith('data:image/svg')) {
      urls.push(src);
    }
  }
  return unique(urls);
}

type JsonObject = Record<string, unknown>;

function firstOffer(offers: unknown): JsonObject | undefined {
  const offer = toList(offers).find(isObject);
  // An AggregateOffer may list the real offers inside; prefer the first of those.
  return offer && isObject(toList(offer.offers).find(isObject)) && offer.price === undefined
    ? { ...offer, ...firstOffer(offer.offers) }
    : offer;
}

function offerCount(offer: JsonObject | undefined, microOffer: Element | undefined): number {
  const raw = offer?.offerCount ?? (microOffer ? microText(microOffer, 'offerCount') : null);
  return toNumber(raw) ?? 0;
}

function priceSpecification(offer: JsonObject | undefined): JsonObject | undefined {
  return toList(offer?.priceSpecification).find(isObject);
}

function genericSellerName(offer: JsonObject | undefined, microOffer: Element | undefined): string | null {
  const seller = offer?.seller;
  if (isObject(seller) && isString(seller.name)) return seller.name.trim();
  if (isString(seller)) return seller.trim();

  const microSeller = microOffer ? itemprop(microOffer, 'seller')[0] : undefined;
  return microText(microSeller, 'name') ?? (microSeller ? valueOf(microSeller) : null);
}

/** schema.org microdata: <div itemscope itemtype="https://schema.org/Product">. */
function findMicrodataProduct(doc: Document): Element | undefined {
  return [...doc.querySelectorAll('[itemscope][itemtype]')].find((el) =>
    /schema\.org\/Product$/i.test(el.getAttribute('itemtype') ?? ''),
  );
}

/** Properties of this item only: a nested item's own "name" (a Brand, a Seller) is not ours. */
function itemprop(scope: Element, name: string): Element[] {
  return [...scope.querySelectorAll(`[itemprop~="${name}"]`)].filter(
    (el) => el.parentElement?.closest('[itemscope]') === scope,
  );
}

/** The value of a microdata property: `content`, then `src`/`href`, then the text. */
function valueOf(el: Element): string | null {
  const attr = ['content', 'src', 'href']
    .map((name) => el.getAttribute(name)?.trim())
    .find((value) => value);
  return attr || el.textContent?.trim() || null;
}

function microText(scope: Element | undefined, name: string): string | null {
  if (!scope) return null;
  for (const el of itemprop(scope, name)) {
    const value = valueOf(el);
    if (value) return value;
  }
  return null;
}

function microImages(scope: Element | undefined): string[] {
  if (!scope) return [];
  return itemprop(scope, 'image')
    .map(valueOf)
    .filter((value): value is string => value !== null);
}

function microPrice(scope: Element | undefined): { price: number | null; currency: string | null } {
  const raw = microText(scope, 'price');
  const parsed = raw ? parsePriceText(raw) : { price: null, currency: null };
  // A machine-readable value ("1200.50") is exact; text like "1.200,50 lei" goes through the parser.
  const price = raw && /^\d+(?:\.\d+)?$/.test(raw) ? Number(raw) : parsed.price;
  return { price, currency: microText(scope, 'priceCurrency') ?? parsed.currency };
}

const PRICE_SKIP_CLASS = /old|was|before|strike|regular|vechi|initial|installment|rate|shipping|livrare/i;

/** Finds a visible price such as "1.299,99 lei"; the currency must be written next to it. */
function priceFromElements(doc: Document): { price: number | null; currency: string | null } {
  const candidates = doc.querySelectorAll('[class*="price" i], [id*="price" i], [data-testid*="price" i]');
  const found = new Map<string, { price: number | null; currency: string | null }>();
  for (const el of candidates) {
    const text = el.textContent?.replace(/\s+/g, ' ').trim() ?? '';
    if (text.length === 0 || text.length > 40) continue;
    if (PRICE_SKIP_CLASS.test(`${el.className} ${el.id}`) || el.closest('del, s, strike')) continue;
    const parsed = parsePriceText(text);
    if (parsed.price !== null && parsed.currency !== null) found.set(`${parsed.price} ${parsed.currency}`, parsed);
  }
  // Several different prices means a listing or a related-products block, not one product.
  return found.size === 1 ? [...found.values()][0]! : { price: null, currency: null };
}

/** A lone <h1> is the product title on most shops; several of them means we cannot tell. */
function loneHeading(doc: Document): string | null {
  const headings = [...doc.querySelectorAll('h1')]
    .map((h) => h.textContent?.replace(/\s+/g, ' ').trim())
    .filter((text): text is string => Boolean(text));
  return headings.length === 1 ? (headings[0] ?? null) : null;
}

const BUY_BUTTON =
  /adaug[a\u0103]\s+[i\u00ee]n\s+co[s\u0219\u015f]|cump[a\u0103]r[a\u0103]\s+acum|comand[a\u0103]\s+acum|add\s+to\s+(?:cart|basket|bag)|buy\s+now/i;

function hasBuyButton(doc: Document): boolean {
  return [...doc.querySelectorAll('button, a, input[type="submit"], input[type="button"]')].some((el) =>
    BUY_BUTTON.test(el.textContent || el.getAttribute('value') || ''),
  );
}

const MIN_IMAGE_SIZE = 300;
const MAX_FALLBACK_IMAGES = 5;

function findJsonLdProduct(doc: Document): JsonObject | undefined {
  for (const script of doc.querySelectorAll('script[type="application/ld+json"]')) {
    let data: unknown;
    try {
      data = JSON.parse(script.textContent ?? '');
    } catch {
      continue;
    }
    const product = flattenJsonLd(data).find((node) => toList(node['@type']).includes('Product'));
    if (product) return product;
  }
  return undefined;
}

function flattenJsonLd(data: unknown): JsonObject[] {
  if (Array.isArray(data)) return data.flatMap(flattenJsonLd);
  if (!isObject(data)) return [];
  return [data, ...flattenJsonLd(data['@graph'])];
}

/** JSON-LD images can be a URL, a list of URLs or ImageObjects with a `url` or `contentUrl`. */
function imageUrls(value: unknown): string[] {
  return toList(value)
    .map((image) => (isObject(image) ? (image.url ?? image.contentUrl) : image))
    .filter(isString);
}

function largeImages(doc: Document): string[] {
  return [...doc.images]
    .filter((img) => (img.naturalWidth || img.width) >= MIN_IMAGE_SIZE && (img.naturalHeight || img.height) >= MIN_IMAGE_SIZE)
    .map((img) => img.currentSrc || img.src)
    .slice(0, MAX_FALLBACK_IMAGES);
}

function detectSite(url: string, doc?: Document): string {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname;
    const known = findAdapter(host);
    if (known) return known.id;
    if (host === 'localhost' || host === '127.0.0.1') {
      if (parsed.pathname.includes('olx')) return 'olx';
      if (parsed.pathname.includes('emag')) return 'emag';
      if (doc) {
        if (doc.title?.toLowerCase().includes('olx.ro')) return 'olx';
        if (doc.title?.toLowerCase().includes('emag.ro')) return 'emag';
        if (doc.querySelector('[data-cy="ad_title"], [data-testid="ad-price-container"]')) {
          return 'olx';
        }
        if (doc.querySelector('.product-gallery, .product-new-price, .page-title')) {
          return 'emag';
        }
      }
    }
    return host;
  } catch {
    return 'unknown';
  }
}

function hasLinkTo(doc: Document, target: string): boolean {
  return [...doc.links].some((link) => {
    const href = link.href || link.getAttribute('href') || '';
    return href.includes(target);
  });
}

function meta(doc: Document, property: string): string | null {
  const element = doc.querySelector<HTMLMetaElement>(
    `meta[property="${property}"], meta[name="${property}"]`,
  );
  return element?.content || null;
}

function absolute(src: string, doc: Document): string {
  return new URL(src, doc.baseURI).href;
}

function toNumber(value: unknown): number | null {
  const number = typeof value === 'number' ? value : Number.parseFloat(String(value ?? ''));
  return Number.isFinite(number) ? number : null;
}

function toList(value: unknown): unknown[] {
  if (value === undefined || value === null) return [];
  return Array.isArray(value) ? value : [value];
}

function optional<T>(value: T | null): T[] {
  return value === null ? [] : [value];
}

function unique(values: string[]): string[] {
  return [...new Set(values)];
}

function asString(value: unknown): string | null {
  return isString(value) ? value : null;
}

function isString(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0;
}

function isObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Longest policy text sent to the backend, in characters. Keep in sync with schemas.py. */
export const MAX_POLICY_TEXT = 20000;
const MAX_POLICY_PAGES = 2;
const RETURN_LINK = /politica\s+de\s+retur|drept(?:ul)?\s+de\s+retragere|\bretur|returnar|\breturn/i;
const TERMS_LINK = /termeni|condi[t\u021b\u0163]ii|\bterms\b/i;

/**
 * Same-origin links to the shop's return policy and terms, return pages first.
 * Other origins are skipped: the content script can only read the shop's own pages.
 */
export function findPolicyLinks(doc: Document): string[] {
  const base = doc.baseURI || 'https://localhost/';
  let origin: string;
  try {
    origin = new URL(base).origin;
  } catch {
    return [];
  }
  const returns: string[] = [];
  const terms: string[] = [];
  for (const link of doc.links) {
    const raw = link.getAttribute('href') || '';
    let target: URL;
    try {
      target = new URL(raw, base);
    } catch {
      continue;
    }
    if (target.origin !== origin || !/^https?:$/.test(target.protocol)) continue;
    target.hash = '';
    const href = target.href;
    if (href === base.split('#')[0] || returns.includes(href) || terms.includes(href)) continue;
    const label = `${decodeURIComponent(target.pathname).replace(/[/_-]+/g, ' ')} ${link.textContent ?? ''}`;
    if (RETURN_LINK.test(label)) returns.push(href);
    else if (TERMS_LINK.test(label)) terms.push(href);
  }
  return [...returns, ...terms].slice(0, MAX_POLICY_PAGES);
}

/** Visible text of an HTML document, without scripts, styles and page chrome. */
export function htmlToText(html: string, doc: Document): string {
  const parsed = doc.implementation.createHTMLDocument('');
  parsed.documentElement.innerHTML = html;
  parsed.querySelectorAll('script, style, noscript, template, nav, header, footer').forEach((el) => el.remove());
  const main = parsed.querySelector('main, article') ?? parsed.body;
  return (main?.textContent ?? '').replace(/\s+/g, ' ').trim();
}

/**
 * Fetches the shop's return policy and terms pages and returns their text, or null when
 * none could be read. A failed page is skipped; this never throws.
 */
export async function fetchPolicyText(
  doc: Document,
  fetchPage: (url: string) => Promise<Response> = (url) => fetch(url, { credentials: 'omit' }),
): Promise<string | null> {
  const parts: string[] = [];
  for (const url of findPolicyLinks(doc)) {
    try {
      const response = await fetchPage(url);
      if (!response.ok || !/html|text/i.test(response.headers.get('content-type') ?? 'text/html')) continue;
      const text = htmlToText(await response.text(), doc);
      if (text) parts.push(text);
    } catch {
      // Unreachable or blocked page: leave it out.
    }
  }
  const text = parts.join('\n\n').slice(0, MAX_POLICY_TEXT).trim();
  return text || null;
}
