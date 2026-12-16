# Store screenshots

The Chrome Web Store screenshots and promo tiles in [`docs/store/`](../../docs/store/)
come from the real extension, opened on a made-up shop page, with a stand-in backend (#111).

- **The shop is fictional.** *Magazin Exemplu* does not exist. The listing photos are AI-generated:
  they are [`qa/images/ai/cat_mug.png`](../images/ai/cat_mug.png), with the title of a book
  in the background painted out, plus a close-up crop. We don't use a real shop or brand in
  the store's images, and don't present a real company's page as an example.
- **The results are illustrative.** [`results.json`](results.json) holds what the
  stand-in backend returns. The seller checks and the photo summaries are the real backend's
  output for this page. The legal report is written by hand in the real report's format,
  citing the articles it would find. We don't use the mock data (`shared/mock-analysis.json`),
  because it is labelled `[MOCK]`.

## Retaking them

After a visible change to the popup, from the repository root:

```bash
cd extension
WXT_API_URL=http://magazin-exemplu.test:8090 npm run build
cd ../qa/e2e
npm ci
node store-screenshots.mjs        # or: node store-screenshots.mjs en
```

The script serves the shop and the stand-in API on `127.0.0.1:8090`. Chromium resolves
`magazin-exemplu.test` to that address, so the extension's own host permission covers both.
For each language it writes `docs/store/<lang>-1-images.png`, `-2-seller.png`,
`-3-legal.png` (1280×800) and `<lang>-promo-440x280.png`. Set `CHROME_PATH` if Playwright's
Chromium is somewhere else. Rebuild the extension normally afterwards: this build can only
talk to the fake shop.
