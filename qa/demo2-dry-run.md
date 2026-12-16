# Demo 2 dry run (#108)

A full rehearsal on the **hosted** backend, before Demo 2 is presented. Tick every box;
anything that doesn't match the expected result becomes an issue with an owner, and
blockers are fixed before the demo.

Run it from a fresh browser profile with the extension built against the server
(`WXT_API_URL=https://<server>` then `npm run build` in `extension/`, and load
`extension/.output/chrome-mv3` unpacked). Note the date, the commit of `main` and the
server address at the top of your notes.

## 0. Server

- [ ] `curl https://<server>/health` → `{"status":"ok"}` over HTTPS, with a valid certificate (no browser warning).
- [ ] `docker compose -f deploy/compose.yml ps` → `caddy`, `api`, `worker`, `db`, `redis` all `running` / `healthy`.
- [ ] `deploy/.env` has `AI_MODE=real`, `LLM_API_KEY`, `POSTGRES_PASSWORD` and `SELLER_HASH_SECRET` set (look, don't paste them anywhere).
- [ ] The laws are ingested: the legal tab of any shop listing shows cited articles (step 2).

## 1. The four demo pages (offline copies)

Serve them with `python -m http.server 8001 --directory qa/pages` and analyse each one.
Expected values are in each folder's `expected.json`.

| Page | Photos | Seller | Legal tab |
|---|---|---|---|
| [ ] `legitimate-shop/` (espressor) | all low AI probability (about 0–15%) | trader, CUI found and active at ANAF, ANPC/SOL present | rights with citations; no warnings about missing links |
| [ ] `ai-photos/` (CrystalGlow lamp) | high AI probability (about 85%+) on the AI photos | trader, CUI found | rights with citations |
| [ ] `suspicious-seller/` (iPhone at 850 RON) | — | no CUI; ANPC/SOL missing → warnings | warnings for the failed checks; the "no returns" clause flagged with a quote and an article |
| [ ] `marketplace-individual/` (bicycle) | low AI probability | private seller | the private-seller summary (consumer law doesn't apply) |

For each page also check:

- [ ] Photos on the page get their badges; the popup's photo summary matches.
- [ ] Every legal claim has at least one citation, and each citation opens `legislatie.just.ro`.
- [ ] Nothing says `[MOCK]` (that would mean the server runs in mock mode).
- [ ] Time from clicking Analyse to the full result: note it (target: under 30 s).

## 2. Real marketplaces

Pick one live listing on each and analyse it. The adapters exist for all of them; what
matters is that the popup is complete and readable, not a specific score.

- [ ] OLX (a private seller) — private-seller legal summary; photo-reuse check runs.
- [ ] eMAG (a marketplace seller) — trader, CUI, legal links, rights with citations.
- [ ] Vinted
- [ ] Altex or Flanco — no photo-reuse warning (manufacturer photos are expected there).
- [ ] One shop with a return-policy link — the terms check shows `checked` (or flagged clauses with quotes), not `check-unavailable`.

## 3. Language

- [ ] Browser/extension in Romanian: every text in the popup is Romanian, including photo signals, seller checks, error messages and the legal report.
- [ ] Switch to English and analyse again: everything is English.

## 4. Account

- [ ] Sign up with a test email; a too-short password is refused with a clear message.
- [ ] Analyse a page and **Save** it; it appears in the saved-pages list on the settings page.
- [ ] Open it from the list: the full result shows without a new analysis.
- [ ] Remove it from the list.
- [ ] Sign out and sign in again; the saved pages are still there.
- [ ] Wrong password → the same message as an unknown email.
- [ ] Settings → **Export my data** downloads `constantae-export-<date>.json` with the account and saved pages, and no password.
- [ ] Settings → **Delete my account** asks for confirmation; after it, signing in with that account fails.

## 5. Limits and failure modes

- [ ] Analyse more than the hourly limit while signed out (or lower `ANALYZE_RATE_LIMIT_ANON` for the test) → a clear "too many requests" message, not a crash.
- [ ] A page that isn't a product → the "not a product page" state with "Analyse anyway".
- [ ] Stop the `api` container for a moment → the popup says the server can't be reached; start it again and retry works.

## 6. After the run

- [ ] File each problem as an issue (steps, expected, actual, screenshot) and assign an owner.
- [ ] Re-test the blockers once fixed.
- [ ] Write the result (date, commit, what passed, open issues) as a comment on #108.
