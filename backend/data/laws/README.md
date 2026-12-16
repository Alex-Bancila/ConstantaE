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

The last three were copied from the portal's current consolidated form on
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
the five laws above. Measured on 16 December 2026, after adding the title search and
the everyday-word expansion (see `app/ai/rag/retrieval.py`):

| Questions | Before (body text + vectors) | Now (+ titles, expanded words) |
| --- | --- | --- |
| OUG 34/2014 and OG 21/1992 (1-10) | 3/10 (Q4, Q7, Q10) | 6/10 (Q1-3, Q5, Q6, Q10; Q4 and Q7 lost) |
| OUG 140/2021, Legea 193/2000, Legea 365/2002 (11-20) | 3/10 | 5/10 |
| All | 6/20 | 11/20 |

With only OUG 34/2014 and OG 21/1992 (main before this change) the old search found
3/10 for Q1-10, but different ones: Q1 ("în cât timp pot returna un produs") was a hit,
with art. 9 third. The new laws pushed art. 9 out of the top 5, because nothing in an
article's text contains "returna" and the vector search ranked OUG 140/2021 art. 9
first. Matching titles ("Dreptul de retragere") and adding the law's own word for
"returna" put it back in second place; `tests/test_retrieval.py` checks it against a
real database (`RAG_TEST_DATABASE_URL`).

The word list was written while looking at these 20 questions, so these numbers are
optimistic. Long articles (OUG 34/2014 art. 6, 8, 13 and 29) still take places that
belong to the expected article.
