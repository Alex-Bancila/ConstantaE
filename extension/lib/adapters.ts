import type { PageData } from './types';

/**
 * Site-specific extraction for the main Romanian marketplaces and shops (issue 95, owner: Stefana).
 *
 * The generic extractor in extract.ts runs first. An adapter fills what it cannot read: the
 * seller, the kind of seller, and on some sites a gallery or the price the buyer pays.
 *
 * `sellerType` rules, because the backend drops the CUI, ANPC, SOL and return-policy checks for
 * "private":
 *  - "private" needs evidence on the page (a label, or a platform flag), never a guess;
 *  - "shop" is a retailer selling its own stock;
 *  - "business" is a company selling on a marketplace;
 *  - null means we could not tell, and the backend keeps all its checks.
 */
export type SellerType = NonNullable<PageData['sellerType']>;

export interface SellerContext {
  doc: Document;
  /** Seller name found by the generic or site-specific extractor. */
  name: string | null;
  /** The seller's block on the page, when the adapter knows where it is. */
  block: Element | null;
  /** Visible CUI outside the page footer (the footer holds the platform's own company data). */
  cui: string | null;
}

export interface SiteAdapter {
  /** Value of `PageData.site`. */
  id: string;
  /** Domains the adapter handles; subdomains match too. */
  hosts: string[];
  /**
   * True when many different sellers use the site. The company data in its footer belongs to the
   * platform, so it is not reported as the seller's CUI.
   */
  marketplace?: boolean;
  title?(doc: Document): string | null;
  /** Price as the buyer sees it. When present it replaces the structured price. */
  priceText?(doc: Document): string | null;
  images?(doc: Document): string[];
  /** Where the seller is described, used for the seller type and a CUI shown there. */
  sellerBlock?(doc: Document): Element | null;
  /** `structuredName` is the seller from JSON-LD or microdata, if any. */
  sellerName?(doc: Document, structuredName: string | null): string | null;
  sellerType(context: SellerContext): SellerType | null;
}

// Character classes for Romanian letters, written as escapes so the file survives any editor:
// a-breve, a-circumflex, s-comma (and the older s-cedilla), t-comma (and t-cedilla), i-circumflex.
const A = '[a\\u0103\\u00e2]';
const S = '[s\\u0219\\u015f]';
const T = '[t\\u021b\\u0163]';
// JavaScript's \b only knows ASCII letters, so it cannot end a word that ends in an accent.
const END = '(?![a-z\\u00c0-\\u024f])';

const PRIVATE_LABEL = new RegExp(`\\bpersoan${A}\\s+(?:fizic${A}|privat${A})${END}|\\bparticular\\b`, 'i');
const BUSINESS_LABEL = new RegExp(
  `\\bpersoan${A}\\s+juridic${A}${END}|\\bfirm${A}${END}|\\bcompanie\\b|\\bsocietate\\b|\\bagen${T}ie\\b|\\bdealer\\b|\\bprofesionist\\b`,
  'i',
);
/** "SC Mobilier SRL", "Ionescu PFA", "Alfa S.A." */
const COMPANY_NAME = /(?:^|\s)S\.?C\.?\s|\b(?:SRL|S\.R\.L\.?|SA|S\.A\.|PFA|SNC|SCS)\b/;

export function looksLikeCompany(name: string | null): boolean {
  return name !== null && COMPANY_NAME.test(name);
}

/** Private, business, or null when the text says neither or both. */
export function sellerTypeFromText(text: string): SellerType | null {
  const isPrivate = PRIVATE_LABEL.test(text);
  const isBusiness = BUSINESS_LABEL.test(text);
  if (isPrivate === isBusiness) return null;
  return isPrivate ? 'private' : 'business';
}

function clean(text: string | null | undefined): string {
  return (text ?? '').replace(/\s+/g, ' ').trim();
}

/** Text of an element with a space between neighbouring elements (	extContent runs them together). */
export function spacedText(el: Element): string {
  const parts: string[] = [];
  const walk = (node: Node) => {
    for (const child of node.childNodes) {
      if (child.nodeType === 3) parts.push(child.textContent ?? '');
      else if (child.nodeType === 1) walk(child);
    }
  };
  walk(el);
  return clean(parts.join(' '));
}

function firstText(doc: Document, selectors: string): string | null {
  return clean(doc.querySelector(selectors)?.textContent) || null;
}

/** An element whose whole text is exactly one of the labels, e.g. a "Persoana fizica" pill. */
function leafWithText(doc: Document, pattern: RegExp): Element[] {
  return [...doc.querySelectorAll('div, span, p, a, li, strong, small')].filter(
    (el) => el.children.length === 0 && pattern.test(clean(el.textContent)),
  );
}

/**
 * "Vandut de: Name", "Vanzator Name" or a label with the name in the next element. Returns the
 * name and the element that wraps both, which is where the seller type is read from.
 */
function labelledSeller(doc: Document, label: string): { name: string; block: Element } | null {
  const withName = new RegExp(`^(?:${label})\\s*:?\\s*(.+)$`, 'i');
  const alone = new RegExp(`^(?:${label})\\s*:?$`, 'i');
  const elements = [...(doc.body?.querySelectorAll('p, div, span, li, dt, dd, label, strong, small, td') ?? [])];

  for (const el of elements) {
    const text = clean(el.textContent);
    if (text.length > 150) continue;
    const match = withName.exec(text);
    if (match?.[1]) {
      const name = clean(el.querySelector('a')?.textContent) || match[1];
      return { name, block: el };
    }
  }
  for (const el of elements) {
    if (!alone.test(clean(el.textContent))) continue;
    const next = el.nextElementSibling;
    const name = clean(next?.querySelector('a')?.textContent) || clean(next?.textContent);
    if (name && name.length <= 100) return { name, block: el.parentElement ?? el };
  }
  return null;
}

function blockBySelector(doc: Document, selectors: string): Element | null {
  return doc.querySelector(selectors);
}

const OLX_SELLER_BLOCK = [
  '[data-testid="user-profile-link"]',
  '[data-cy="seller-card"]',
  '[data-testid="seller-card"]',
  '[data-testid="ad-contact-profile-card"]',
].join(', ');

/**
 * OLX states the kind of account in a chip in the ad's details: "Persoana fizica" or "Firma". A
 * business also links to its own storefront on a subdomain (shop.olx.ro). Without any of those,
 * the card says nothing about the account, so the type stays unknown.
 */
const OLX_CHIP = new RegExp(
  `^(?:persoan${A}\\s+(?:fizic${A}|privat${A})|firm${A}|companie|persoan${A}\\s+juridic${A})$`,
  'i',
);

const olx: SiteAdapter = {
  id: 'olx',
  hosts: ['olx.ro'],
  marketplace: true,
  sellerBlock: (doc) => blockBySelector(doc, OLX_SELLER_BLOCK),
  sellerType({ doc, block, name, cui }) {
    const chip = leafWithText(doc, OLX_CHIP)[0];
    const fromChip = chip ? sellerTypeFromText(clean(chip.textContent)) : null;
    if (fromChip) return fromChip;
    const fromCard = block ? sellerTypeFromText(spacedText(block)) : null;
    if (fromCard) return fromCard;
    const href = block?.getAttribute('href') ?? '';
    if (/^https?:\/\/[a-z0-9-]+\.olx\.ro\//i.test(href) && !/^https?:\/\/www\./i.test(href)) return 'business';
    return cui || looksLikeCompany(name) ? 'business' : null;
  },
};
/** eMAG sells its own stock ("shop") and hosts third-party companies ("business"). */
const emag: SiteAdapter = {
  id: 'emag',
  hosts: ['emag.ro'],
  sellerBlock: (doc) => blockBySelector(doc, '.product-vendor-details, .seller-info, [data-test="seller-name"]'),
  sellerType({ name }) {
    if (!name) return null;
    // Dante International is eMAG's company; its name is shown as the seller on some pages.
    return /^(?:emag|dante\s+international)\b/i.test(name) ? 'shop' : 'business';
  },
};

/** Vinted: a member is private unless the page flags the account as a business. */
const vinted: SiteAdapter = {
  id: 'vinted',
  hosts: ['vinted.ro'],
  marketplace: true,
  title: (doc) => firstText(doc, 'h1'),
  // The structured price is in the seller's currency (a Hungarian listing says HUF); the buyer
  // sees and pays the price in the site's own currency.
  priceText: (doc) => firstText(doc, '[data-testid="item-price"] p, [data-testid="item-price"]'),
  images(doc) {
    const urls = [...doc.querySelectorAll<HTMLImageElement>('[data-testid^="item-photo-"] img')]
      .map((img) => img.getAttribute('src') ?? img.getAttribute('data-src') ?? '')
      .filter((src) => src !== '' && !src.startsWith('data:'));
    return [...new Set(urls)];
  },
  sellerBlock: (doc) => doc.querySelector('[data-testid="profile-username"]')?.closest('a') ?? null,
  sellerName: (doc, structured) => firstText(doc, '[data-testid="profile-username"]') ?? structured,
  sellerType({ doc, block, name }) {
    const scripts = [...doc.querySelectorAll('script:not([src])')].map((s) => s.textContent ?? '').join('\n');
    // The page data of the listing carries `"business":true|false` (escaped inside the script).
    const flag = /\\?"business\\?"\s*:\s*(true|false)/.exec(scripts)?.[1];
    if (flag === 'true') return 'business';
    const text = clean(doc.body?.textContent);
    if (new RegExp(`v${A}nz${A}tor\\s+profesionist|\\bpro\\s+seller\\b|\\bbusiness\\s+seller\\b`, 'i').test(text)) {
      return 'business';
    }
    return block && name ? 'private' : null;
  },
};

/** Lajumate marks every seller box with "Persoana fizica" or a company label. */
const lajumate: SiteAdapter = {
  id: 'lajumate',
  hosts: ['lajumate.ro'],
  marketplace: true,
  title: (doc) => firstText(doc, 'h1'),
  sellerBlock(doc) {
    const label = leafWithText(doc, new RegExp(`^(?:persoan${A}\\s+(?:fizic${A}|privat${A}|juridic${A})|firm${A}|companie|societate|profesionist)$`, 'i'))
      .find((el) => el.parentElement?.querySelector('p'));
    return label?.parentElement ?? null;
  },
  sellerName(doc, structured) {
    const block = lajumate.sellerBlock?.(doc);
    return clean(block?.querySelector('p')?.textContent) || structured;
  },
  sellerType({ block, name }) {
    // Only the label inside the seller box counts. The "Persoana fizica" pill in the ad's
    // details describes the listing, and a block-less page tells us nothing.
    if (!block) return looksLikeCompany(name) ? 'business' : null;
    return sellerTypeFromText(spacedText(block)) ?? (looksLikeCompany(name) ? 'business' : null);
  },
};

const SELLER_LABEL = `v${A}ndut(?:\\s+${S}i\\s+livrat)?\\s+de|v${A}nz${A}tor|v${A}ndut\\s+${S}i\\s+expediat\\s+de`;

/**
 * Okazii names the seller in `.item-seller` and states the type: "Tip vanzator: persoana fizica"
 * or "companie". The legal name shown there is preferred over the username in the structured data.
 */
const okazii: SiteAdapter = {
  id: 'okazii',
  hosts: ['okazii.ro'],
  marketplace: true,
  sellerBlock: (doc) =>
    blockBySelector(doc, '.seller-type-line') ??
    blockBySelector(doc, '.item-seller') ??
    labelledSeller(doc, SELLER_LABEL)?.block ??
    null,
  sellerName: (doc, structured) =>
    firstText(doc, '.item-seller a, .item-seller') ?? structured ?? labelledSeller(doc, SELLER_LABEL)?.name ?? null,
  sellerType({ doc, block, name }) {
    const line = firstText(doc, '.seller-type-line');
    const fromLine = line ? sellerTypeFromText(line.replace(/^.*?:/, '')) : null;
    const fromBlock = block ? sellerTypeFromText(spacedText(block)) : null;
    return fromLine ?? fromBlock ?? (looksLikeCompany(name) ? 'business' : null);
  },
};
/** Publi24: classifieds from private people, companies and agencies. */
const publi24: SiteAdapter = {
  id: 'publi24',
  hosts: ['publi24.ro'],
  marketplace: true,
  sellerBlock: (doc) =>
    blockBySelector(doc, '.user-profile-info, [class*="seller" i], [class*="advertiser" i]') ??
    labelledSeller(doc, `v${A}nz${A}tor|anun${T}${A}tor`)?.block ??
    null,
  sellerName(doc, structured) {
    const named = blockBySelector(doc, '.user-profile-name, [class*="seller" i] [class*="name" i], [class*="advertiser" i] [class*="name" i]');
    return clean(named?.textContent) || structured || labelledSeller(doc, `v${A}nz${A}tor|anun${T}${A}tor`)?.name || null;
  },
  sellerType({ block, name }) {
    const fromText = block ? sellerTypeFromText(spacedText(block)) : null;
    return fromText ?? (looksLikeCompany(name) ? 'business' : null);
  },
};

/**
 * A retailer sells its own stock ("shop"). When the page names a different company as the
 * seller ("Vandut de X"), the product comes from a marketplace partner ("business").
 */
function retailer(id: string, host: string, brand: RegExp): SiteAdapter {
  return {
    id,
    hosts: [host],
    sellerBlock: (doc) => labelledSeller(doc, SELLER_LABEL)?.block ?? null,
    sellerName: (doc, structured) => labelledSeller(doc, SELLER_LABEL)?.name ?? structured,
    sellerType({ name }) {
      return name && !brand.test(name) ? 'business' : 'shop';
    },
  };
}

const altex = retailer('altex', 'altex.ro', /^altex\b/i);
const flanco = retailer('flanco', 'flanco.ro', /^flanco\b/i);

export const ADAPTERS: readonly SiteAdapter[] = [olx, emag, vinted, okazii, publi24, lajumate, altex, flanco];

export function findAdapter(host: string): SiteAdapter | undefined {
  const name = host.toLowerCase();
  return ADAPTERS.find((adapter) =>
    adapter.hosts.some((domain) => name === domain || name.endsWith(`.${domain}`)),
  );
}

export function adapterById(id: string): SiteAdapter | undefined {
  return ADAPTERS.find((adapter) => adapter.id === id);
}
