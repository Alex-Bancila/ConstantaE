# API contract

The data the extension and the backend exchange. JSON fields use camelCase.

Source of truth in code: [`backend/app/schemas.py`](../backend/app/schemas.py) and
[`extension/lib/types.ts`](../extension/lib/types.ts). Full examples:
[`shared/example-page.json`](../shared/example-page.json) (request) and
[`shared/mock-analysis.json`](../shared/mock-analysis.json) (response).

## `POST /analyze`

Starts an analysis of one product page.

**Request: `PageData`**, what the content script extracted:

| Field             | Type           | Meaning                                                   |
| ----------------- | -------------- | --------------------------------------------------------- |
| `url`             | string         | Page address                                              |
| `site`            | string \| null | `"olx"`, `"emag"` or the host name                        |
| `title`           | string \| null | Product title                                             |
| `price`           | number \| null | Price                                                     |
| `currency`        | string \| null | e.g. `"RON"`                                              |
| `images`          | string[]       | Absolute URLs of the product photos                       |
| `seller.name`     | string \| null | Seller or company name                                    |
| `seller.cui`      | string \| null | Company registration number, e.g. `"RO12345678"`          |
| `legalLinks.anpc` | boolean        | Page links to anpc.ro                                     |
| `legalLinks.sol`  | boolean        | Page links to the EU online dispute resolution (SOL) site |
| `hasReturnPolicy` | boolean        | Page shows or links to a return policy                    |

**Response: `AnalysisResponse`**

| Field        | Type                                  | Meaning                                                                |
| ------------ | ------------------------------------- | ---------------------------------------------------------------------- |
| `analysisId` | string                                | Use it with `GET /analyze/{analysisId}`                                |
| `status`     | `"pending"` \| `"done"` \| `"failed"` | See below                                                              |
| `images[]`   | `{ url, aiProbability, signals[] }`   | `aiProbability`: 0 = real photo, 1 = AI-generated. `signals`: why      |
| `trust`      | `{ score, checks[] }` \| null         | `score` 0-100, higher is better. Each check: `{ id, passed, message }` |
| `legal`      | `{ summary, citations[] }` \| null    | Each citation: `{ law, article, text, link }`                          |

## `GET /analyze/{analysisId}`

Returns the same `AnalysisResponse`, or `404` if the id is unknown.

## Pending results

With `ASYNC=false` (the default), `POST /analyze` returns `status: "done"` right away.
With `ASYNC=true`, it returns `status: "pending"` and the AI work runs in the job
queue. The extension then calls `GET /analyze/{analysisId}` every second until the
status is `"done"` or `"failed"`.

## `GET /health`

Returns `{ "status": "ok" }` when the server is up.

## Accounts

Design and reasons: [`accounts.md`](accounts.md). Analysing a page does not need an
account: `/analyze` and `/analyze/{analysisId}` never read the token.

> **Not in code yet.** These endpoints are agreed here first. The matching models in
> `backend/app/schemas.py`, `extension/lib/types.ts` and `shared/` are added in
> [#78](https://github.com/Alex-Bancila/ConstantaE/issues/78) (API) and
> [#87](https://github.com/Alex-Bancila/ConstantaE/issues/87) (extension).

Errors keep FastAPI's shape: `{ "detail": ... }`.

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

### `DELETE /me`

Needs the token. Deletes the account, its sessions and its saved analyses. Returns
`204` with no body.

Errors: `401`.

### Planned: saved analyses

Not agreed yet. When the saved-analyses table
([#83](https://github.com/Alex-Bancila/ConstantaE/issues/83)) is used, saving,
listing and removing will be separate endpoints under `/me`, all needing the token.
TODO(David): propose them in their own issue before building.
