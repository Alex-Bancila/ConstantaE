# Photo reuse across listings (issue #104)

Scam listings often reuse other sellers' photos. We keep a **perceptual fingerprint** of
the first few photos of every analysed listing in Postgres (never the image itself) and,
on each new analysis, say when the same photo already showed up in **other listings by
different sellers**.

It runs in real mode with `DATABASE_URL` set, and adds one possible signal per photo:

- `This photo also appears in N other listings`

This feeds the photo summary (issue #102), which renders it as
"N photos also appear in other sellers' listings."

## How a photo is fingerprinted

`app/ai/vision/reuse.py` computes two independent 64-bit perceptual hashes of the
grayscale photo:

- **dHash**: the photo shrunk to a 9×8 grid; one bit per "is this cell brighter than its
  left neighbour?" comparison.
- **pHash**: the photo shrunk to 32×32; one bit per low-frequency DCT coefficient, set
  when it is above the median.

Both work on a heavily downscaled image, so a **resized or recompressed** copy keeps
(almost) the same bits. Two photos are the same only when **both** hashes agree:
dHash within `DHASH_MAX_DISTANCE = 8` bits and pHash within `PHASH_MAX_DISTANCE = 8`.

**Flat photos are skipped.** A plain colour, or a plain card with a few words on it,
gives a near-empty hash that matches any other flat image (a solid red and a solid blue
image both hash to `0000000000000000`). When the 9×8 grayscale grid has a standard
deviation under `MIN_GRID_STD = 12` (out of 255), the photo gets no fingerprint and is
neither stored nor matched.

Measured on the repo's photos (`qa/images` and `qa/pages`, 39 files; checked by
`tests/test_reuse.py`):

| Comparison | dHash bits | pHash bits |
|---|---|---|
| Copy: half size, 1.5× size, JPEG q40/q75, half size + JPEG q50, 160 px JPEG thumbnail (worst case over every photo) | 4 | 2 |
| Distinct photos, closest pair on dHash | 13 | 26 |
| Distinct photos, closest pair on pHash | 29 | 14 |
| `qa/pages/sample/photo1.png` vs `photo2.png` (different plain cards) | 5 | 4 |

The two plain sample cards would match each other, which is why flat photos are skipped
(their grid deviation is about 5–6; every real photo in `qa/` is above 20). The closest
distinct pair on dHash (13 bits) is rejected by pHash (26 bits), which is why both
hashes must agree.

## Counting listings, not analyses

Rows are keyed by the listing's **canonical URL** (`app/db.py`, `listing_key`): scheme,
host (lowercase, without `www.`) and path, with no query string or fragment. Analysing
a listing again **replaces** its rows, so it never counts twice. N is the number of
distinct other listings whose photo matches.

Limitation: a site that puts the listing ID only in the query string would make its
listings share one key. That can only lower N, never raise it.

## Telling sellers apart

A listing's seller identity (`app/db.py`, `seller_identity`) is the seller **CUI**
(normalised, so `RO2864518`, `RO 2864518` and `2864518` are one seller), else the
seller **name** (lowercase, single spaces), else the page **host**. Reuse is flagged
only for listings with a different seller, so a seller's own catalogue is never
reported.

The identity is **never stored in clear**: only `seller_hash`, an HMAC-SHA256 keyed
with `SELLER_HASH_SECRET`. Equal identities give equal hashes, which is all matching
needs. Without the secret the server falls back to a plain SHA-256 and logs a warning;
a plain hash of a common name can be reversed by guessing, so **a public server must
set `SELLER_HASH_SECRET`**. Changing the secret makes old rows stop matching sellers
(they then only expire).

## Storage and retention

Migration `0003_add_image_phashes.py` adds `image_phashes`:

| Column | Note |
|---|---|
| `listing_url` | canonical listing URL (see above) |
| `seller_hash` | HMAC of the seller identity, never the name or CUI |
| `dhash`, `phash` | 16-char hex perceptual hashes |
| `seen_at` | when the listing was last analysed |

Rows older than `PHOTO_REUSE_RETENTION_DAYS` (default **90**) are not matched, and every
save deletes them. Only the hashes are stored, never the image bytes or the image URLs.

## Cost and time

| What | Value |
|---|---|
| Model / API calls | 0 (local hashes, no LLM) |
| Extra image downloads | up to 3 per analysis, shared with the #103 check; none when neither `LLM_API_KEY` nor `DATABASE_URL` is set |
| Postgres queries per analysis | 1 read (recent rows of other sellers), 1 retention delete, 1 listing delete, up to 3 inserts |
| Per-analysis overhead | logged as `reuse=<ms>` in the analysis log line |

The lookup compares hashes in Python (Postgres cannot index Hamming distance); the
retention limit keeps the table bounded. Without `DATABASE_URL`, or on any database
error, the check logs a warning and leaves the images unchanged, so it never breaks an
analysis.
