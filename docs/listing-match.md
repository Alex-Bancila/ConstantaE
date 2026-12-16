# Listing-photo match: cost and time

The optional listing-photo check (issue #103) asks a Claude vision model, in **one
call per analysis**, whether each of the first few product photos shows the item named
in the listing title and whether it looks like a stock/catalogue photo. It runs in
real mode only and adds two possible signals per photo:

- `Photo does not match the listing title`
- `Looks like a stock or catalogue photo`

These feed the photo summary (issue #102).

## What drives cost and time

- **One request per analysis.** All photos (at most `MAX_IMAGES = 3`) go in a single
  multimodal message, so an analysis makes one vision call regardless of photo count.
- **Caching.** Each photo's verdict is cached in Redis by the image content hash plus
  the title hash (`listingmatch:<imgHash>:<titleHash>`, TTL `IMAGE_CACHE_TTL_SECONDS`,
  7 days by default). A re-analysis of the same photos under the same title makes no
  call at all; if only some photos are new, only the new ones are sent.
- **Short output.** The model returns a small JSON array (`max_tokens = 1024`), so the
  output token count is tiny; cost is dominated by the image input tokens.

### Token cost of one call

Anthropic bills an image at roughly `(width * height) / 750` input tokens, capped at
about 1600 tokens for a large image. Three photos plus the short prompt is therefore on
the order of **3,000–5,000 input tokens** and **under 100 output tokens** per analysis.
At Claude Sonnet pricing ($3 / million input, $15 / million output) that is about
**$0.01–$0.02 per uncached analysis**, and **$0** for a cached re-analysis.

## How to measure accuracy and time

From `backend/`, with `LLM_API_KEY` set in `.env`:

```bash
python -m app.ai.vision.evaluate_listing_match
```

It runs the 10 labeled listings in `tests/data/listing_match_cases.json` (local images
with their expected `matchesTitle` / `isStockOrCatalogue` answers), prints accuracy for
both questions, and reports the median time per call.

## Results

Fill in after a real run (the numbers below are the method, not measured yet):

| What | Value |
|---|---|
| Vision call per analysis | 1 |
| Photos per call | up to 3 |
| Input tokens per call | ~3,000–5,000 (3 photos + prompt) |
| Output tokens per call | < 100 |
| Estimated cost per uncached analysis | ~$0.01–$0.02 |
| Cost per cached re-analysis | $0 |
| Median time per call | _to be measured with `evaluate_listing_match`_ |
| Accuracy on 10 labeled listings | _to be measured_ |
