# API contract

The data the extension and the backend exchange. JSON fields use camelCase.

Source of truth in code: [`backend/app/schemas.py`](../backend/app/schemas.py) and
[`extension/lib/types.ts`](../extension/lib/types.ts). Full examples:
[`shared/example-page.json`](../shared/example-page.json) (request) and
[`shared/mock-analysis.json`](../shared/mock-analysis.json) (response).

## `POST /analyze`

Starts an analysis of one product page.

**Request: `PageData`**, what the content script extracted:

| Field | Type | Meaning |
|---|---|---|
| `url` | string | Page address |
| `site` | string \| null | `"olx"`, `"emag"`, `"vinted"`, `"okazii"`, `"publi24"`, `"lajumate"`, `"altex"`, `"flanco"` or the host name |
| `sellerType` | `"shop"` \| `"business"` \| `"private"` \| null | Seller classification; null means unknown and preserves the existing checks |
| `title` | string \| null | Product title |
| `price` | number \| null | Price |
| `currency` | string \| null | e.g. `"RON"` |
| `images` | string[] | Absolute URLs of the product photos |
| `seller.name` | string \| null | Seller or company name |
| `seller.cui` | string \| null | Company registration number, e.g. `"RO12345678"` |
| `legalLinks.anpc` | boolean | Page links to anpc.ro |
| `legalLinks.sol` | boolean | Page links to an out-of-court dispute resolution site: the ANPC SAL (`reclamatiisal.anpc.ro`) or EU online dispute resolution platform (`ec.europa.eu/consumers/odr`) |
| `hasReturnPolicy` | boolean | Page shows or links to a return policy |
| `policyText` | string \| null | Text of the shop's return policy and terms pages, read from same-origin links on the page. At most 20000 characters (longer is rejected with `422`). Optional; null when no page could be read |
| `language` | `"ro"` \| `"en"` | Language of the texts in the response, see [Language](#language). Optional, defaults to `"ro"`; any other value is rejected with `422` |

**Response: `AnalysisResponse`**

| Field | Type | Meaning |
|---|---|---|
| `analysisId` | string | Use it with `GET /analyze/{analysisId}` |
| `status` | `"pending"` \| `"done"` \| `"failed"` | See below |
| `images[]` | `{ url, aiProbability, signals[] }` | `aiProbability`: 0 = real photo, 1 = AI-generated. `signals`: why |
| `trust` | `{ score, checks[], notices[] }` \| null | `score` 0-100 or null when there is not enough seller evidence; checks affect the score and notices are informational |
| `legal` | `LegalReport` \| null | See [Legal report](#legal-report) below |
| `photoSummary` | string \| null | One to three sentences explaining the listing photo verdict, based only on image signals and in the request `language`; null when no photos are available |

## `GET /analyze/{analysisId}`

For `sellerType: "private"`, CUI/ANAF, ANPC, SOL and return-policy checks are omitted from
the trust report and score. The report retains applicable checks such as HTTPS and
suspicious price, but its score is null because those checks do not establish seller
trustworthiness. The private-sale notice is returned in the request language. For `null`,
`"shop"` and `"business"`, the existing check behaviour is retained.

Returns the same `AnalysisResponse`, or `404` if the id is unknown.

## Legal report

`legal` tells the buyer what they can do about this purchase. Every claim cites at
least one article; the backend drops any claim the LLM didn't base on a retrieved
article.
A citation shows where a claim comes from, not that the claim is right: the LLM can
still misread an article, which is why every citation links to the full text.

| Field | Type | Meaning |
|---|---|---|
| `summary` | string | All claims in one text, with the citations inline: `"... (OUG 34/2014, art. 9)"`. Kept for clients that only show text |
| `citations[]` | `Citation` | Every article cited anywhere in the report |
| `sellerKind` | `"trader"` \| `"private"` \| `"unknown"` | From `sellerType`: `shop` and `business` are traders, `null` is unknown. Consumer law only applies to traders |
| `rights.withdrawal[]` | `CitedClaim` | Right of withdrawal. For private sellers: that consumer law (and so the 14 days) doesn't apply |
| `rights.guarantee[]` | `CitedClaim` | Legal guarantee (OUG 140/2021). For private sellers: the Civil Code guarantee against hidden defects |
| `rights.complaints[]` | `CitedClaim` | Where to complain (ANPC, out-of-court settlement). Empty for private sellers |
| `warnings[]` | `CitedClaim` + `checkId` | What the law says about one failed trust check; `checkId` is the `trust.checks[].id` |
| `terms.status` | `"unknown"` \| `"unreadable"` \| `"check-unavailable"` \| `"checked"` | The check of `policyText`: `unknown` = not checked (private seller), `unreadable` = no `policyText` sent, `check-unavailable` = the check failed (LLM or database down, or an answer we couldn't read, and no fixed pattern matched), `checked` = `terms.clauses` is the result. A check that fails is never reported as `checked` with no clauses |
| `terms.clauses[]` | `{ quote, explanation, appliesTo, citations[] }` | Clauses that break consumer law. `quote` appears in `policyText` (ignoring case, spacing and diacritics; a quote shortened with `…` has its pieces in order), `explanation` is in the request `language`, `citations` is never empty. Empty when `checked` and nothing is wrong |
| `terms.incomplete` | boolean | `true` when part of the check couldn't be trusted: a flag from the model was dropped (its quote isn't in `policyText` or it cites nothing), the model's answer was unusable and only the fixed patterns ran, or `policyText` tries to instruct the AI. The clauses shown are still valid |
| `incomplete` | boolean | `true` when the report could not be fully generated: the LLM was down or gave no claim we could cite (`summary` then says so, `citations` lists every article found and `rights`/`warnings` are empty), or a failed trust check has no warning |

`CitedClaim` is `{ text, appliesTo, citations[] }`: `text` is one or two sentences in
the request `language`, `appliesTo` is `"trader"`, `"private"` or `"all"` (`"all"`
when the seller kind is unknown) and `citations` is never empty.

`Citation` is `{ law, article, text, link }`: `article` is `"Art. 9"` or `"Anexa"`,
`text` is the article (cut to 500 characters) and always stays in **Romanian**, the
only authoritative version, and `link` is the law on legislatie.just.ro.

`policyText` is page content: the backend checks it in a separate LLM call, as data,
and keeps a flag only if its quote is really in `policyText` and it cites an article
the backend supplied. See `backend/app/ai/rag/terms.py`.

## Pending results

With `ASYNC=false` (the default), `POST /analyze` returns `status: "done"` right away.
With `ASYNC=true`, it returns `status: "pending"` and the AI work runs in the job
queue. The extension then calls `GET /analyze/{analysisId}` every second until the
status is `"done"` or `"failed"`.

## `GET /health`

Returns `{ "status": "ok" }` when the server is up.

## Language

The extension sends the browser UI language as `language` (`"ro"` or `"en"`; Romanian
when the browser is in any other language). Without `language` the backend uses Romanian.
Any other value, `null` included, is rejected with `422`, like any invalid field.

The response splits into prose and codes:

- **Prose follows `language`:** the trust `checks[].message` and `notices[]`,
  `photoSummary` and the legal report. (With `AI_MODE=real`, the legal summary is still
  always Romanian until the legal report work of #137 lands.)
- **Image `signals[]` are canonical English codes in every language**, such as
  `"No camera EXIF data"` or `"Model score 0.87 (<model>)"`. The photo summary, the image
  cache and the tests rely on them, so they never change with `language`. The extension
  translates them for display (`extension/lib/signals.ts`); a signal it does not know is
  shown as it is.

So a Romanian popup has no English text: the backend writes the prose in Romanian and the
extension translates the signals.

An analysis keeps the language of the `POST /analyze` that started it:
`GET /analyze/{analysisId}` and a saved analysis return the same texts. Analysing again in
the other language gives a new `analysisId`. The image results that are reused between
analyses hold only the language-neutral signal codes, so a cached image never brings back
the other language.

Error details (`{ "detail": "..." }`) follow the `Accept-Language` request header, which
the extension sets to the same language: `ro` or `en` by weight, Romanian when the header
is missing or names neither. A `422` from request validation keeps FastAPI's list of
errors, whose `msg` texts stay in English; read `type` and `loc` instead.

Not translated: names and data from the page or from ANAF (product, company, camera and
AI tool names), law names and the quoted article texts in `citations[].text`, which stay
in Romanian.

## Accounts

Design and reasons: [`accounts.md`](accounts.md). Analysing a page does not need an
account: `/analyze` and `/analyze/{analysisId}` never read the token.

> **Status.** `/auth/*`, `GET /me` ([#78](https://github.com/Alex-Bancila/ConstantaE/issues/78), David)
> and `/me/analyses` ([#79](https://github.com/Alex-Bancila/ConstantaE/issues/79), David) are built: models in
> `backend/app/schemas.py` and `extension/lib/types.ts`, examples in
> `shared/example-auth-response.json`, `shared/example-user.json`,
> `shared/example-saved-analysis-list.json` and `shared/example-saved-analysis.json`. Still to come:
> [#84](https://github.com/Alex-Bancila/ConstantaE/issues/84) (`GET /me/export` and `DELETE /me`, Marius) and
> [#87](https://github.com/Alex-Bancila/ConstantaE/issues/87) / [#88](https://github.com/Alex-Bancila/ConstantaE/issues/88) (extension, Filip).

Errors keep FastAPI's shape: `{ "detail": ... }`. A `422` lists what is wrong without
echoing the rejected value (`input` is left out), so a password is never sent back.
The account endpoints return `503` when the server has no database configured.

The endpoints below that need a signed-in user take the session token in a header:

```
Authorization: Bearer <token>
```

A missing, unknown, expired or logged-out token gives `401`.

### `POST /auth/signup`

Creates an account and signs the user in.

**Request**

| Field      | Type   | Meaning                                              |
| ---------- | ------ | ---------------------------------------------------- |
| `email`    | string | A valid email. Trimmed and lowercased by the backend |
| `password` | string | 8 to 128 characters                                  |

**Response `201`: `AuthResponse`**

| Field       | Type            | Meaning                                                      |
| ----------- | --------------- | ------------------------------------------------------------ |
| `token`     | string          | The session token. Shown only this once. Send it as `Bearer` |
| `expiresAt` | string          | When the token stops working (ISO 8601, UTC)                 |
| `user`      | `{ id, email }` | The new account                                              |

Errors: `409` the email already has an account, `422` invalid email or password,
`429` too many attempts.

### `POST /auth/login`

Same request and same `AuthResponse` as sign-up, with status `200`.

Errors: `401` for a wrong email **or** a wrong password (one message for both),
`422` invalid input, `429` too many failed attempts.

### `POST /auth/logout`

Needs the token. Deletes that session. Returns `204` with no body. Calling it again
with the same token returns `401`.

### `GET /me`

Needs the token. Returns the signed-in user.

**Response `200`: `User`**

| Field       | Type   | Meaning                                      |
| ----------- | ------ | -------------------------------------------- |
| `id`        | string | User id (UUID)                               |
| `email`     | string | Email, lowercase                             |
| `createdAt` | string | When the account was created (ISO 8601, UTC) |

Errors: `401`.

### `GET /me/export`

Built in [#84](https://github.com/Alex-Bancila/ConstantaE/issues/84) (Marius). Needs the
token. Returns all data stored for the signed-in account as JSON (never includes password
hashes or session token hashes).

**Response `200`: `AccountExport`**

| Field           | Type                          | Meaning                                       |
| --------------- | ----------------------------- | --------------------------------------------- |
| `exportedAt`    | string                        | When the export was generated (ISO 8601, UTC) |
| `user`          | `User`                        | `{ id, email, createdAt }`, same as `GET /me` |
| `savedAnalyses` | `ExportedSavedAnalysis[]`     | Every saved page, newest first (see below)    |

`ExportedSavedAnalysis` is `{ id, analysisId, url, title, site, savedAt, result }`: the
same fields as a saved-pages list entry, plus the full `AnalysisResponse` that was saved.

Errors: `401`.

### `DELETE /me`

Built in [#84](https://github.com/Alex-Bancila/ConstantaE/issues/84) (Marius). Needs the
token. Deletes the account, its sessions and its saved analyses. Returns `204` with no
body.

Errors: `401`.

### Saved analyses ([#79](https://github.com/Alex-Bancila/ConstantaE/issues/79))

Backed by the `saved_analyses` table
([#83](https://github.com/Alex-Bancila/ConstantaE/issues/83)):

| Endpoint | Success | What it does |
|---|---|---|
| `POST /me/analyses` | `201` first save, `200` duplicate | Saves an analysis by `analysisId` |
| `GET /me/analyses` | `200` | Lists saved pages newest first with cursor pagination |
| `GET /me/analyses/{id}` | `200` | Returns the saved result without running it again |
| `DELETE /me/analyses/{id}` | `204` | Removes the saved page |

All endpoints require `Authorization: Bearer <token>` (`401` otherwise) and return `503`
when the account database is unavailable. Saving is idempotent; duplicate saves keep
the original `id` and `savedAt`. The path `id` is the saved entry UUID, not the analysis ID.

`POST` accepts only `{ "analysisId": "..." }`. The result must exist in Redis and be
finished; expired or unknown analyses return `404`, and pending or failed analyses return
`409`. Page URL, title and site are captured server-side and saving is only available
while the Redis result and page metadata still exist (24 hours by default).

List queries accept `limit` (1 to 50, default 20) and an opaque `cursor`. The cursor
is a base64url keyset cursor for `(savedAt, id)`. Invalid cursors and invalid limits
return `422`. The response is:

```json
{ "items": [SavedAnalysisSummary], "nextCursor": "opaque" | null }
```

Detail responses are `{ "entry": SavedAnalysisSummary, "analysis": AnalysisResponse }`.
Each summary includes `id`, `analysisId`, `url`, `title`, `site`, `savedAt`, and
`scores.imageProbability`, `scores.sellerScore`, and `scores.legalSources`. Full examples:
[`shared/example-saved-analysis-list.json`](../shared/example-saved-analysis-list.json) and
[`shared/example-saved-analysis.json`](../shared/example-saved-analysis.json).

`GET /me/analyses/{id}` and `DELETE /me/analyses/{id}` return `404` for unknown ids,
malformed UUIDs, or pages owned by another user.
