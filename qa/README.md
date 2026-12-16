# QA (owner: Ovidiu)

| Folder | What goes in it |
|---|---|
| `pages/` | Product pages saved offline, so the demo doesn't break when a listing disappears. Contains offline demo pages and expected results |
| `images/real/`, `images/ai/` | Labeled images for measuring the AI detector's accuracy |
| `e2e/` | End-to-end tests that load the built extension into Chromium |
| `terms/` | Return-policy and terms texts with the illegal clauses they contain, for the terms check (see `terms/README.md`) |
| `demo2-dry-run.md` | The Demo 2 rehearsal checklist: steps and expected results on the hosted backend (#108) |

The repository is public: only commit pages and images you are allowed to publish
(your own photos, AI images you generated, or openly licensed ones). Keep the rest in
the team's shared drive.

## Demo Pages (Saved Offline)

The demo pages in `qa/pages/` cover 4 key test scenarios:

1. **`pages/legitimate-shop/`**: Legitimate, fully compliant Romanian e-commerce listing (eMAG style) for an espresso machine (*De'Longhi Magnifica S*). Valid CUI, ANPC/SOL links, 30-day return policy, authentic photos.
2. **`pages/ai-photos/`**: Legitimate seller with synthetic, AI-generated product images (*CrystalGlow Orb*). Tests AI vision detection on photos with high AI probability.
3. **`pages/suspicious-seller/`**: Rogue scam listing (*iPhone 16 Pro Max* replica at 850 RON). Missing CUI, missing ANPC/SOL links, countdown pressure banner, illegal clause waiving return rights.
4. **`pages/marketplace-individual/`**: Peer-to-peer (C2C) classifieds listing (OLX style) for a bicycle. Private individual seller, authentic phone photos, no trader registration.
5. **`pages/sample/`**: Minimal starter page used by the end-to-end smoke test.

### Serving offline with `python -m http.server`

Serve all pages at once:

```bash
python -m http.server 8001 --directory qa/pages
```

Then open [http://localhost:8001/](http://localhost:8001/) for the demo hub, or directly:
- [http://localhost:8001/legitimate-shop/product.html](http://localhost:8001/legitimate-shop/product.html)
- [http://localhost:8001/ai-photos/product.html](http://localhost:8001/ai-photos/product.html)
- [http://localhost:8001/suspicious-seller/product.html](http://localhost:8001/suspicious-seller/product.html)
- [http://localhost:8001/marketplace-individual/product.html](http://localhost:8001/marketplace-individual/product.html)
- [http://localhost:8001/sample/product.html](http://localhost:8001/sample/product.html)

Or serve any individual page directory directly:

```bash
python -m http.server 8001 --directory qa/pages/legitimate-shop
```
Then open http://localhost:8001/product.html.

See [`qa/pages/README.md`](pages/README.md) and each folder's `expected.json` for the written expected results.

## End-to-end test suite

Checks every demo page against its expected results in Chromium with the extension loaded.

Needs:
1. Backend running on port 8000 (`uvicorn app.main:app --reload` from `backend/`)
2. Demo pages server running on port 8001 (`python -m http.server 8001 --directory qa/pages`)
3. Built extension in `extension/.output/chrome-mv3` (`npm run build` from `extension/`)

Run the entire suite with one command:

```bash
cd qa/e2e
npm install
npx playwright install chromium
npm test
```

### What the suite checks for each page

| Test / Demo Page | Expected Badges | Popup Verification | Screenshots Saved |
|---|---|---|---|
| **Legitimate shop** (`legitimate-shop`) | 3 badges (`AI x%`) | All 3 sections ('AI-generated images', 'Seller trust', 'Your rights') | `legitimate-shop-popup.png`, `legitimate-shop-page.png` |
| **AI photos** (`ai-photos`) | 2 badges (`AI x%`) | All 3 sections loaded | `ai-photos-popup.png`, `ai-photos-page.png` |
| **Suspicious seller** (`suspicious-seller`) | 1 badge (`AI x%`) | All 3 sections loaded | `suspicious-seller-popup.png`, `suspicious-seller-page.png` |
| **Marketplace individual** (`marketplace-individual`) | 2 badges (`AI x%`) | All 3 sections loaded | `marketplace-individual-popup.png`, `marketplace-individual-page.png` |
| **Starter sample** (`sample`) | 2 badges (`AI x%`) | All 3 sections loaded | `sample-popup.png`, `sample-page.png` |

To test a single page instead of all:

```bash
TEST_PAGE=legitimate-shop npm test
```

When a test fails, `smoke.mjs` saves `<page>-FAILED-popup.png` and
`<page>-FAILED-page.png` in `qa/e2e/screenshots/`.

### In CI

The `e2e` job in `.github/workflows/ci.yml` runs on every pull request. It starts Redis,
Postgres (migrated with `alembic upgrade head`), the backend in mock mode
(`AI_MODE=mock`, `ANAF_CHECK=false`) and the demo pages, builds the extension, then runs
`flow.mjs`, `accounts.mjs` and `smoke.mjs` in headless Chromium. When it fails, the
screenshots and the server logs are uploaded as the `e2e-failure` artifact of the run.

### An account from start to end (`accounts.mjs`)

`node --test qa/e2e/accounts.mjs` signs up, analyses a demo page, saves it, finds it in
the list and opens it, checks that another account gets 404 and that a logged-out token
stops working, deletes the account, then checks that the token gets 401 and the saved
page is gone. It needs the same servers as `flow.mjs`, and the backend needs
`DATABASE_URL`: accounts answer 503 without a database. The security rules behind it
are tested in `backend/tests/test_account_security.py` (issue #107).

In mock mode every image gets a fixed fake score, so `flow.mjs` skips the
`aiProbabilityRange` check of `expected.json` for each score marked `[MOCK]`. Real scores
are always checked, as are the image count, the trust checks and the legal report. Run it
against a backend with `AI_MODE=real` to check the ranges too.

## Extraction accuracy per field and per site

`flow.mjs` also compares the fields extracted by `extension/lib/extract.ts` against each
page's `expected.json` (`pageData`). The added site pages are simplified offline fixtures
modelled on each site (using JSON-LD and Open Graph markup), not live scraped pages. Private
sellers' names, phone numbers, and personal photos are anonymized or replaced with safe
offline assets.

| Site / Page | `title` | `price` | `currency` | `images` | `seller.name` | `seller.cui` | `legalLinks.anpc` | `legalLinks.sol` | `hasReturnPolicy` | Site Accuracy |
|---|---|---|---|---|---|---|---|---|---|---|
| **eMAG** (`legitimate-shop`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Boutique** (`ai-photos`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Rogue Shop** (`suspicious-seller`) | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | 8/9 (88.9%) |
| **OLX** (`marketplace-individual`) | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | 8/9 (88.9%) |
| **Vinted** (`vinted`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Okazii** (`okazii`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Publi24** (`publi24`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Lajumate** (`lajumate`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Altex** (`altex`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Flanco** (`flanco`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 9/9 (100%) |
| **Field Accuracy** | **10/10 (100%)** | **10/10 (100%)** | **10/10 (100%)** | **10/10 (100%)** | **8/10 (80%)** | **10/10 (100%)** | **10/10 (100%)** | **10/10 (100%)** | **10/10 (100%)** | **88/90 (97.8%)** |
