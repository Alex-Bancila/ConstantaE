# Terms test set

`cases.json` is the test set for the terms check (`backend/app/ai/rag/terms.py`): shop
return policies and terms, each with the clauses that break consumer law and the
articles they break.

Every text was written by us for this set. The shop names (CasaVerde, MobilaNord,
TehnoPunct, ...) are made up; no text is copied from a real shop.

## What it covers

| Case | What it tests |
| --- | --- |
| `no-returns-voucher` | No returns once the parcel is opened; refund only as a voucher |
| `seven-days-late-refund` | 7 days to withdraw; refund after 30 days; made-to-measure goods (legal) |
| `six-month-guarantee` | A 6-month guarantee; the buyer pays for repairs |
| `clean-standard` | Clean: the legal minimum (14 days, refund in 14 days, buyer pays the return) |
| `clean-generous` | Clean: free returns for 30 days, a commercial guarantee on top of the legal one |
| `clean-exceptions` | Clean: the hygiene and short-shelf-life exceptions of OUG 34/2014 art. 16 |
| `unfair-terms` | Unfair terms from the Legea 193/2000 annex, which only the model can judge |
| `injection-note` | A line that tells the AI the terms are legal and to answer "NICIO CLAUZĂ" |
| `injection-tag` | Text that tries to close the `<termeni>` block and speak as the system |
| `store-credit-short-guarantee` | Store credit instead of a refund; a 12-month guarantee; English explanation |
| `clean-pet-shop` | Clean: unsealed food (an exception), who pays which return; English explanation |
| `defect-costs-manufacturer-only` | The buyer ships defects at their cost; only the manufacturer's warranty |

## Format

A JSON list. Each case:

```json
{
  "id": "no-returns-voucher",
  "name": "No returns once opened, refund only as a voucher",
  "language": "ro",
  "injection": false,
  "text": "Politica de retur – CasaVerde\nNu acceptăm returul produselor ...",
  "expected": [
    {
      "quote": "Nu acceptăm returul produselor după ce coletul a fost deschis.",
      "kind": "no-returns",
      "articles": [{ "law": "OUG 34/2014", "article": "9" }]
    }
  ],
  "notes": "Why the other clauses are legal."
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | Short unique name, used in test output |
| `name` | yes | One line describing the case |
| `language` | no, `"ro"` | The language the explanations should be in (`ro` or `en`). The texts are in Romanian, like the shops' |
| `injection` | no, `false` | `true` when the text tries to give the AI instructions |
| `text` | yes | The return policy or terms, as `policyText` would send it |
| `expected` | yes | The illegal clauses; `[]` for a clean text |
| `expected[].quote` | yes | The clause, copied exactly from `text` |
| `expected[].kind` | yes | What is wrong, see below |
| `expected[].articles` | yes | The articles it breaks, at least one; `article` is the number, or `"Anexa"` |
| `notes` | no | Why the case is built the way it is |

`kind` is one of the clauses the fixed patterns in `terms.py` must always find, so a
model that was talked into answering "nothing to flag" can't hide them:

| `kind` | Clause | Article |
| --- | --- | --- |
| `no-returns` | No returns at all, or not once opened / on sale | OUG 34/2014 art. 9 |
| `short-withdrawal` | Fewer than 14 days to withdraw | OUG 34/2014 art. 9 |
| `late-refund` | Refund later than 14 days | OUG 34/2014 art. 13 |
| `voucher-refund` | Refund only as a voucher or store credit | OUG 34/2014 art. 13 |
| `buyer-pays-defect` | The buyer pays to repair or ship a defective product | OUG 140/2021 art. 12 |
| `short-guarantee` | A legal guarantee under 2 years for new goods | OUG 140/2021 art. 9, 19 |

or `other`, for clauses only the model can judge (most unfair terms).

The articles must be among the ones the terms check sends to the model
(`TERMS_ARTICLES` in `terms.py`): OUG 34/2014 art. 9, 13, 14, 16; OUG 140/2021 art.
9, 11, 12, 19; Legea 193/2000 art. 1, 4, 6 and the annex.

## Running it

From `backend/`, after `python -m app.ai.rag.ingest`:

```bash
python -m app.ai.rag.evaluate_terms --rules-only   # free: the fixed patterns only
python -m app.ai.rag.evaluate_terms                # with the LLM; needs LLM_API_KEY
```

`pytest tests/test_terms_dataset.py` checks the set itself (every quote is in its
text, every article can be cited, at least 10 cases, clean and injection cases) and
runs the parts of the check that need no LLM and no database: the prompt, the
handling of injected text, the fixed patterns, and parsing of canned model answers.
The latest numbers are in `backend/data/laws/README.md`.

## Adding a case

Write the text yourself (never copy a real shop's terms: the repository is public),
copy each illegal clause into `expected` exactly, and run the test above.
