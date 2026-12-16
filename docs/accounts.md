# Accounts and sign-in

How sign-in works. Agreed before anyone builds it, so the database, the API and the
extension match. Issue: [#77](https://github.com/Alex-Bancila/ConstantaE/issues/77).

Built in:

- API: [#78](https://github.com/Alex-Bancila/ConstantaE/issues/78) (David) and [#84](https://github.com/Alex-Bancila/ConstantaE/issues/84) (`GET /me/export`, `DELETE /me` — Marius)
- Saved-analyses API: [#79](https://github.com/Alex-Bancila/ConstantaE/issues/79) (David)
- Tables and migrations: [#83](https://github.com/Alex-Bancila/ConstantaE/issues/83) (Marius)
- Extension screens: [#87](https://github.com/Alex-Bancila/ConstantaE/issues/87) and [#88](https://github.com/Alex-Bancila/ConstantaE/issues/88) (Filip)

The endpoints themselves are in [`api-contract.md`](api-contract.md).

## In short

- Sign up and log in with **email + password**.
- Passwords are hashed with **Argon2id**. They are never stored or logged in clear text.
- After sign-in the backend gives the extension an **opaque session token**. The
  database stores only a hash of it. Log-out deletes the session.
- The extension keeps the token in `browser.storage.local` and sends it as
  `Authorization: Bearer <token>`.
- **Analysing a page works without an account.** An account is only for features
  that need to remember you, such as saved analyses.

## Passwords

- Hash with **Argon2id** through `argon2-cffi`, with the library defaults. Argon2id has
  no 72-byte input limit like bcrypt.
- On every log-in call `check_needs_rehash`. If the parameters have been raised since
  the password was saved, store the new hash.
- Length: at least 8 and at most 128 characters. The maximum stops someone sending a
  huge password just to burn CPU on hashing. No rules about digits or symbols.
- Emails are trimmed and lowercased before they are stored or compared, so
  `Ana@x.ro` and `ana@x.ro` are the same account.
- A password never appears in a log line, an error message or a response body. Use
  pydantic `SecretStr`. FastAPI's default 422 response echoes the input it rejected,
  so the tests must check that neither a 422 nor the logs contain the password.

## Session token

We use an **opaque session token**, not a JWT.

Why:

- Log-out has to really invalidate the token. With an opaque token that is deleting
  one row. A JWT stays valid until it expires unless we add a deny list.
- No refresh flow for the extension's background worker to get wrong.
- No signing keys to manage and rotate.
- One database lookup per request is nothing at our size.

How it works:

- Generate it with `secrets.token_urlsafe(32)` (256 bits of randomness).
- Return the plain token **once**, in the response to sign-up or log-in.
- Store only its **SHA-256 hash** in `sessions.token_hash`. A fast hash is fine here
  because the token is random, unlike a password. A leaked database then does not
  leak usable tokens.
- Lifetime: **30 days**, renewed when used. To avoid a write on every request, extend
  `expires_at` only if `last_used_at` is more than 1 day old.
- **Log-out** deletes that session row. The token stops working immediately.
- Expired sessions are deleted (for example at each log-in, or by a daily job).
- Sessions live in **Postgres**, not Redis. Redis holds expiring analysis results; a
  session must survive a Redis restart.

## In the extension

- Only the **background worker** reads or writes the token, in
  `browser.storage.local`. The popup asks the background worker; the content script
  never touches the token, and nothing is ever put in the shop's page.
- `lib/api.ts` (`request()`) adds `Authorization: Bearer <token>` when a token is saved.
- On a `401` the background worker deletes the saved token and the popup shows the
  signed-out screen.
- New messages between the popup and the background worker (in `lib/messages.ts`):
  `SIGN_UP`, `LOG_IN`, `LOG_OUT`, `GET_ME`.
- The account panel on the options page (Saved pages) has **Export my data** and
  **Delete my account** (`EXPORT_ACCOUNT`, `DELETE_ACCOUNT`). The export is saved as
  `constantae-export-YYYY-MM-DD.json` from the options page with a Blob, so the
  extension needs no `downloads` permission. Deleting asks for an in-page confirmation,
  then removes the saved token like log-out does.
- `wxt.config.ts` needs the `storage` permission. Today it has only `activeTab`.
- The extension talks to the API over HTTPS in production. A bearer token sent over
  plain HTTP can be read by anyone on the network. `http://localhost` is fine for
  development.

## Analysing without an account

`POST /analyze` and `GET /analyze/{analysisId}` do **not** read the token and never
return `401`. A signed-in user, a signed-out user and a user with an old token all get
the same result. This keeps the main feature working for everyone.

When saved analyses are built, saving will be a separate call that needs the token.
It will not change `/analyze`.

## What we store

| Table                                                                          | Fields                                                                                                     | How long                                         |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| `users`                                                                        | `id` (UUID), `email` (unique, lowercase), `password_hash`, `created_at`                                    | Until the user deletes the account               |
| `sessions`                                                                     | `id`, `user_id` (deleted with the user), `token_hash` (unique), `created_at`, `expires_at`, `last_used_at` | Until it expires or the user logs out            |
| `saved_analyses` ([#83](https://github.com/Alex-Bancila/ConstantaE/issues/83)) | `id`, `user_id` (deleted with the user), `analysis_id`, `url`, `title`, `site`, `result`, `saved_at`; unique on `(user_id, analysis_id)` | Until the user removes it or deletes the account |

We do **not** store IP addresses, device names or raw tokens. We log no passwords and
no tokens. Analyses made while signed out are not linked to anyone.

Two optional photo checks (real mode only) keep or send data about the **listing**, not
the user:

- **Photo reuse** ([#104](https://github.com/Alex-Bancila/ConstantaE/issues/104),
  [details](photo-reuse.md)): the `image_phashes` table keeps, for up to 3 photos of each
  analysed listing, two perceptual hashes (64-bit numbers that cannot be turned back into
  the photo), the listing's URL (without tracking parameters), and a keyed hash (HMAC) of
  the seller's CUI or name, never the name itself. Rows are only ever added, never
  replaced by a later submission. Rows are deleted after
  `PHOTO_REUSE_RETENTION_DAYS` (90 days by default) and are not linked to any user.
- **Listing match** ([#103](https://github.com/Alex-Bancila/ConstantaE/issues/103),
  [details](listing-match.md)): when `LLM_API_KEY` is set, up to 3 of the listing's
  photos and its title are sent to Anthropic's API to ask whether the photos show the
  product. The verdict is cached in Redis for `IMAGE_CACHE_TTL_SECONDS` (7 days by
  default), keyed by hashes of the photo and the title.

The people using the extension are in the EU, so GDPR applies. We keep only what
sign-in needs: `GET /me/export` exports the account's stored data and `DELETE /me`
deletes the account, its sessions and its saved analyses
([#84](https://github.com/Alex-Bancila/ConstantaE/issues/84)). The permanent copy of an
analysis in the `analyses` table holds the page, not the user, so it stays.

## Protecting log-in

- A wrong email and a wrong password return the **same** `401` message.
- When the email is unknown, still hash a dummy password, so the response time does
  not reveal which emails have accounts.
- Brute-force limit, kept in Redis: about 5 failed log-ins per 15 minutes for the same
  email and IP, then `429`. When Redis is not configured
  ([#82](https://github.com/Alex-Bancila/ConstantaE/issues/82)), fall back to an
  in-memory counter. The exact numbers can be tuned in `config.py`.
- Sign-up cannot hide that an email is taken (`409`). The same limit applies to it.
- The CORS setting in `main.py` lists `Authorization` explicitly in `allow_headers`.

## Not now

Left out on purpose. If one of these becomes a need, it gets its own issue.

- **Email verification and password reset.** Without a way to reset it, a forgotten
  password means a lost account. This is acceptable for the demo.
- **Log out everywhere**, and ending other sessions when the password changes. Easy to
  add later, because sessions are rows.
- **Roles, social log-in, two-factor.**
