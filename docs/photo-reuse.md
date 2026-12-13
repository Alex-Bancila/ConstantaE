# Photo reuse across listings (issue #104)

Scam listings often reuse other sellers' photos. We keep a **perceptual hash** of every
analysed image in Postgres (never the image itself) and, on each new analysis, say when
the same photo already showed up in a listing by a **different seller**.

It runs in real mode only and adds one possible signal per photo:

- `This photo also appears in N other listings`

This feeds the photo summary (issue #102), which renders it as
"N photos also appear in other sellers' listings."

## How the hash works

`app/ai/vision/reuse.py` computes a 64-bit **difference hash (dHash)**: the image is
reduced to a 9×8 grayscale grid and each pixel is compared with its right neighbour,
giving one bit per comparison. It needs no extra dependency (Pillow + NumPy, both
already used by the detector) and no model call, so it is effectively free.

Because the hash is taken on a heavily downscaled grid, a **resized or recompressed**
copy of the same photo produces the same hash or one only a few bits away. Two hashes
are treated as the same photo when their Hamming distance is at most
`MATCH_MAX_DISTANCE = 10`.

Measured on textured test images (`tests/test_reuse.py`):

| Transformation | Hamming distance |
|---|---|
| Resize (e.g. 150×160, 500×480) | 0 |
| JPEG re-encode (quality 40–90) | 0 |
| Resize + JPEG together | 0 |
| Unrelated photos | ~31–37 |

The gap between "same photo after resize/recompress" (single digits) and "unrelated
photo" (~32) is wide, so the threshold of 10 catches recompressed copies without ever
flagging distinct images.

## Telling sellers apart

A listing's seller identity is a `seller_key` (`app/db.py`): the seller **CUI** if
present, else the seller **name**, else the page **host**. Reuse is only flagged when
the stored hash belongs to a *different* `seller_key`, so re-analysing one page, or a
single seller's own catalogue, is never reported as reuse.

## Storage

Migration `0003_add_image_phashes.py` adds `image_phashes`:

| Column | Note |
|---|---|
| `analysis_id` | FK to `analyses(id)`, `ON DELETE CASCADE` |
| `url` | the image URL |
| `phash` | 16-char hex dHash |
| `seller_key` | seller identity (see above) |

Only the hash is stored, never the image bytes. Lookup filters by `seller_key <> current`
and compares Hamming distance in Python (Postgres cannot index arbitrary Hamming
distance); the `seller_key` index keeps that scan small.

## Cost and time

| What | Value |
|---|---|
| Model / API calls | 0 (local hash, no LLM) |
| Extra image downloads | 0 (reuses the bytes the #103 check already downloaded) |
| Postgres writes per analysis | up to `MAX_IMAGES` = 3 hash rows |
| Postgres reads per analysis | one scan of other sellers' hashes per photo |
| Per-analysis overhead | logged as `reuse=<ms>` in the analysis log line |

Needs `DATABASE_URL`. Without it (or on any DB error) the check logs a warning and
leaves the images unchanged, so it never breaks an analysis.
