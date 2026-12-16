# Law texts

Put the consolidated text (*forma consolidată*) of each law here as a UTF-8 `.txt`
file, one file per law, named after the law:

- `oug-34-2014.txt`: consumer rights in distance contracts - https://legislatie.just.ro/Public/DetaliiDocumentAfis/257171
  - Published: Monitorul Oficial nr. 427, 11 June 2014
  - Latest incorporated update: 28 May 2022 (OUG 58/2022)
- `og-21-1992.txt`: consumer protection - https://legislatie.just.ro/Public/DetaliiDocumentAfis/269119
  - Republished: Monitorul Oficial nr. 208, 28 March 2007
  - Latest incorporated amendment noted in the source: 7 September 2015 (OG 37/2015)
- `oug-140-2021.txt`: legal guarantee of conformity for goods - https://legislatie.just.ro/Public/DetaliiDocumentAfis/250044
  - Published: Monitorul Oficial nr. 1245, 30 December 2021
  - Latest incorporated update: 23 November 2025 (Legea 190/2025, Art. 18)
- `legea-193-2000.txt`: unfair terms in consumer contracts - https://legislatie.just.ro/Public/DetaliiDocumentAfis/140214
  - Republished: Monitorul Oficial nr. 543, 3 August 2012
  - Latest incorporated update: 28 May 2022 (OUG 58/2022)
- `legea-365-2002.txt`: e-commerce, information duties of online shops - https://legislatie.just.ro/Public/DetaliiDocumentAfis/77218
  - Republished: Monitorul Oficial nr. 959, 29 November 2006
  - Latest incorporated update: 8 October 2024 (Legea 214/2024)
- `codul-civil.txt`: **excerpt** of the Civil Code (Legea 287/2009), only the sale chapter (art. 1.650-1.762), for sales by private sellers, where consumer law doesn't apply - https://legislatie.just.ro/Public/DetaliiDocumentAfis/309285
  - Republished: Monitorul Oficial nr. 505, 15 July 2011
  - Consolidated form of 3 May 2026; only the seller's duties and the guarantee against hidden defects (art. 1650, 1672, 1707-1710, 1714) are stored for search

The last four were copied from the portal's current consolidated form on
13 December 2026. Each file is the page text, one paragraph per line, as for the
first two.

Source: [legislatie.just.ro](https://legislatie.just.ro/). Then run, from the
`backend` folder:

```bash
python -m app.ai.rag.ingest
```

The ingestion command uses `intfloat/multilingual-e5-small` to create
multilingual article embeddings and stores them in PostgreSQL with pgvector.
Set `DATABASE_URL` before running it.

Running it again is safe: it updates the stored articles and deletes the ones the
current chunker no longer produces. Annexes are split off but only the Legea
193/2000 one (the list of unfair clauses) is stored: the OUG 34/2014 withdrawal
form outranked the articles in search. Repealed articles ("Abrogat.") are not
stored either.

Each new law also needs an entry in `LAW_SOURCES` in `app/ai/rag/ingest.py`
(name, link and the article numbers that belong to it) and questions in
`tests/data/legal_questions.json`.

## Retrieval accuracy

`python -m app.ai.rag.evaluate --retrieval-only`, top 3 articles per question, with
every law above. Measured on 16 December 2026, after adding the title search and the
everyday-word expansion (see `app/ai/rag/retrieval.py`):

| Questions | Before (body text + vectors) | Now (+ titles, expanded words) |
| --- | --- | --- |
| OUG 34/2014 and OG 21/1992 (1-10) | 3/10 | 6/10 |
| OUG 140/2021, Legea 193/2000, Legea 365/2002 (11-20) | 3/10 | 4/10 |
| Civil Code, private sellers (21-22) | 0/2 | 0/2 |
| All | 6/22 | 10/22 |

Without the Civil Code excerpt, questions 1-20 score 11/20 (Q17 is lost to Civil Code
art. 1707 once it is stored). The title search and the word expansion put OUG 34/2014
art. 9 back in the top 3 for "în cât timp pot returna un produs": the new laws had
pushed it out of the top 5. The word list was written while looking at these
questions, so these numbers are optimistic.

Long articles (OUG 34/2014 Art. 6, 8, 13 and 29) still take places that belong to the
expected article. That's why the legal report doesn't rely on search for its main
topics: each topic asks for its articles by number (`TRADER_TOPICS` and
`PRIVATE_TOPICS` in `app/ai/rag/report.py`) and search only adds to them.

## Legal report accuracy

`python -m app.ai.rag.evaluate_summary` runs the 12 pages in
`tests/data/legal_summary_cases.json` (shops, private and unknown sellers, failed
checks, Romanian and English) and counts, per report section, whether it cites an
expected article. 24 sections are checked.

| Measured on 13 December 2026 | Result |
| --- | --- |
| Expected article given to the LLM (`--no-llm`) | 24/24 |
| Expected article cited by the report | not measured yet: needs `LLM_API_KEY` |

## Terms check accuracy

`python -m app.ai.rag.evaluate_terms` runs the terms check on the test set in
`qa/terms/cases.json` (#106; the format is in `qa/terms/README.md`): 12 shop texts
we wrote ourselves, 16 illegal clauses, 4 clean texts and 2 texts that try to instruct
the AI. It prints how many illegal clauses were found, how many cite an expected
article, the false flags, and the clean texts that were checked with no flag.

| Measured on 16 December 2026 | Found | Cited | False flags | Clean texts |
| --- | --- | --- | --- | --- |
| Fixed patterns only (`--rules-only`, no LLM) | 12/16 | 12/16 | 0 | 4/4 with no flag |
| With the LLM | not measured yet: needs `LLM_API_KEY` | | | |

The 4 clauses the patterns miss are the ones only the model can judge (unfair terms
from the Legea 193/2000 annex, and a guarantee limited to the manufacturer's). The
patterns were written alongside this set, so 12/12 on the clear-cut clauses is
optimistic. Without the LLM the 4 clean texts and the unfair-terms text come back as
`check-unavailable`: nothing is reported as clean unless the model checked it.
`backend/tests/test_terms_dataset.py` keeps the set valid and checks the parts that
don't need an LLM.
