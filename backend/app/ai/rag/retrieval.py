"""Hybrid search over the stored law articles (owner: Lucas).

`retrieve(query, k)` combines four signals:

1. Exact references. "art. 9 OUG 34/2014" names the article outright, so those
   articles are looked up by (law, article) and always come first.
2. Full-text search with Postgres's Romanian stemmer, for questions that use the
   law's own wording ("dreptul de retragere").
3. Vector similarity with multilingual-e5, for questions in everyday words that
   the law never uses ("returna un produs" vs the law's "retragere ... bunuri").
4. Full-text search over the article titles only ("Dreptul de retragere",
   "Răspunderea vânzătorului"). A title says what the article is about, while the
   body search favours long articles that mention a word many times (OUG 34/2014
   art. 6, 28 and 29 match almost any question).

Before the two full-text searches, a few everyday words are expanded with the law's
own terms (EVERYDAY_TERMS: "returna" -> "retragere", "defect" -> "neconformitate").
Without that, adding OUG 140/2021 and Legea 193/2000 pushed OUG 34/2014 art. 9 out of
the top 5 for "în cât timp pot returna un produs": no body or title contains
"returna", and the new laws took the places the vector search had given it.

Rankings 2, 3 and 4 are merged with Reciprocal Rank Fusion, which only looks at
positions, so the very different score scales never have to be compared.
"""

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.ai.rag.articles import LawArticle, normalize_article_number
from app.ai.rag.database import FULL_TEXT_CONFIG, connect_database
from app.ai.rag.text import normalize_diacritics
from app.config import get_settings

DEFAULT_K = 5
# How many candidates each search contributes before fusion.
CANDIDATES_PER_SEARCH = 20
# The usual RRF constant: it keeps a single first place from outweighing
# an article that ranks well in both searches.
RRF_CONSTANT = 60

# Everyday words (compared without diacritics) and the law's terms for the same thing.
# Only added to the full-text searches; the vector search gets the question as asked.
EVERYDAY_TERMS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), terms)
    for pattern, terms in (
        (r"\breturn\w*|\btrimit\w* inapoi|\bdau inapoi", "retragere retrage"),
        (r"\bbanii? inapoi", "rambursează sumele"),
        (r"\bstricat\w*|\bdefect\w*", "neconformitate"),
        (r"\bmagazin\w*|\bfirm[aei]\w*", "profesionist comerciant"),
        (r"\bgaran[tț]i\w*", "neconformitate răspunde"),
    )
)
_LAW_REFERENCE = re.compile(
    r"\b(?P<kind>O\.?\s*U\.?\s*G\.?|O\.?\s*G\.?|Leg(?:ea|ii|e)\b|L\.)\s*(?:nr\.?\s*)?"
    r"(?P<number>\d+)\s*/\s*(?P<year>\d{4})\b",
    re.IGNORECASE,
)
_ARTICLE_REFERENCE = re.compile(
    r"\bart(?:icolul|icol|\.)?\s*(?P<number>\d+(?:\.\d{3})*(?:\s*\^\s*\d+)?)",
    re.IGNORECASE,
)
_CIVIL_CODE_REFERENCE = re.compile(r"\bCod(?:ul|ului)?\s+civil\b", re.IGNORECASE)
CIVIL_CODE = "Codul civil"


@dataclass(frozen=True)
class RetrievedArticle:
    article: LawArticle
    score: float


@dataclass(frozen=True)
class ArticleReference:
    article_number: str
    law_name: str | None = None


def _law_kind(spelling: str) -> str:
    """ "O.U.G." -> "OUG", "OG" -> "OG", "Legii" / "L." -> "Legea", as stored in law_chunks."""
    lowered = spelling.lower()
    if lowered.startswith("l"):
        return "Legea"
    return "OUG" if "u" in lowered else "OG"


def parse_references(query: str) -> list[ArticleReference]:
    """Find explicit article references such as "art. 9 OUG 34/2014".

    If the query names exactly one law, every article reference is tied to it.
    Otherwise the article number is looked up in every law.
    """
    laws = []
    for match in _LAW_REFERENCE.finditer(query):
        kind = _law_kind(match.group("kind"))
        law = f"{kind} {match.group('number')}/{match.group('year')}"
        if law not in laws:
            laws.append(law)
    if _CIVIL_CODE_REFERENCE.search(query) and CIVIL_CODE not in laws:
        laws.append(CIVIL_CODE)
    law_name = laws[0] if len(laws) == 1 else None

    references: list[ArticleReference] = []
    for match in _ARTICLE_REFERENCE.finditer(query):
        number = normalize_article_number(re.sub(r"\s+", "", match.group("number")))
        reference = ArticleReference(article_number=number, law_name=law_name)
        if reference not in references:
            references.append(reference)
    return references


def expand_query(query: str) -> str:
    """The query plus the law's terms for the everyday words in it (see EVERYDAY_TERMS)."""
    plain = unicodedata.normalize("NFKD", query.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    extra = [terms for pattern, terms in EVERYDAY_TERMS if pattern.search(plain)]
    return " ".join([query, *extra])


def fuse_rankings(
    exact: Sequence[LawArticle],
    rankings: Sequence[Sequence[LawArticle]],
    k: int,
) -> list[RetrievedArticle]:
    """Exact references first, then the other rankings merged by Reciprocal Rank Fusion."""

    def key(article: LawArticle) -> tuple[str, str]:
        return (article.law_name, article.article_number)

    results: list[RetrievedArticle] = []
    seen: set[tuple[str, str]] = set()
    for article in exact:
        if key(article) not in seen:
            seen.add(key(article))
            results.append(RetrievedArticle(article=article, score=1.0))

    scores: dict[tuple[str, str], float] = {}
    articles: dict[tuple[str, str], LawArticle] = {}
    for ranking in rankings:
        for position, article in enumerate(ranking, start=1):
            if key(article) in seen:
                continue
            articles.setdefault(key(article), article)
            scores[key(article)] = scores.get(key(article), 0.0) + 1 / (RRF_CONSTANT + position)

    fused = sorted(scores, key=lambda item: scores[item], reverse=True)
    results.extend(RetrievedArticle(article=articles[item], score=scores[item]) for item in fused)
    return results[:k]


def _row_to_article(row: Sequence[Any]) -> LawArticle:
    law, article, text, link = row[:4]
    return LawArticle(law_name=law, article_number=article, text=text, source_url=link)


def find_references(connection: Any, references: Sequence[ArticleReference]) -> list[LawArticle]:
    found: list[LawArticle] = []
    with connection.cursor() as cursor:
        for reference in references:
            if reference.law_name is None:
                cursor.execute(
                    "SELECT law, article, text, link FROM law_chunks "
                    "WHERE article = %s ORDER BY law",
                    (reference.article_number,),
                )
            else:
                cursor.execute(
                    "SELECT law, article, text, link FROM law_chunks "
                    "WHERE article = %s AND law = %s",
                    (reference.article_number, reference.law_name),
                )
            found.extend(_row_to_article(row) for row in cursor.fetchall())
    return found


# The question's stems OR-ed into one tsquery (see full_text_search).
_STEMS_QUERY = f"""
    SELECT to_tsquery(
        'simple',
        coalesce(string_agg(quote_literal(lexeme), ' | '), '')
    ) AS query
    FROM unnest(to_tsvector('{FULL_TEXT_CONFIG}', %s))
"""


def full_text_search(connection: Any, query: str, limit: int) -> list[LawArticle]:
    # websearch_to_tsquery would AND every word, so a long question matches nothing.
    # Instead the question is stemmed with the same Romanian config as the articles
    # and its stems are OR-ed; ts_rank_cd then prefers articles with more of them.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            WITH q AS ({_STEMS_QUERY})
            SELECT c.law, c.article, c.text, c.link, ts_rank_cd(c.search_vector, q.query)
            FROM law_chunks AS c, q
            WHERE c.search_vector @@ q.query
            ORDER BY 5 DESC, c.id
            LIMIT %s
            """,
            (query, limit),
        )
        return [_row_to_article(row) for row in cursor.fetchall()]


def title_search(connection: Any, query: str, limit: int) -> list[LawArticle]:
    """Full-text search over the first line of each article, its title.

    ts_rank_cd's normalization 2 divides by the title's length, so "Dreptul de
    retragere" ranks above "Obligațiile consumatorului în cazul retragerii" for a
    question about withdrawal. A few hundred titles: no index needed.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            WITH q AS ({_STEMS_QUERY}),
            titles AS (
                SELECT c.id, c.law, c.article, c.text, c.link,
                       to_tsvector('{FULL_TEXT_CONFIG}', split_part(c.text, E'\\n', 1)) AS title
                FROM law_chunks AS c
            )
            SELECT t.law, t.article, t.text, t.link, ts_rank_cd(t.title, q.query, 2)
            FROM titles AS t, q
            WHERE t.title @@ q.query
            ORDER BY 5 DESC, t.id
            LIMIT %s
            """,
            (query, limit),
        )
        return [_row_to_article(row) for row in cursor.fetchall()]


def vector_search(connection: Any, embedding: Sequence[float], limit: int) -> list[LawArticle]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT law, article, text, link, 1 - (embedding <=> %s::vector)
            FROM law_chunks
            ORDER BY embedding <=> %s::vector, id
            LIMIT %s
            """,
            (list(embedding), list(embedding), limit),
        )
        return [_row_to_article(row) for row in cursor.fetchall()]


@lru_cache
def _default_embedder() -> Any:
    # Imported here so that tests and AI_MODE=mock never load the model.
    from app.ai.rag.embeddings import ArticleEmbedder

    return ArticleEmbedder()


def retrieve(
    query: str,
    k: int = DEFAULT_K,
    *,
    connection: Any = None,
    embed_query: Callable[[str], Sequence[float]] | None = None,
) -> list[RetrievedArticle]:
    """Return the k most relevant law articles for a question, best first.

    `connection` and `embed_query` are for tests; by default the database comes
    from DATABASE_URL and the question is embedded with multilingual-e5.
    """
    if k <= 0:
        return []
    query = normalize_diacritics(query).strip()
    if not query:
        return []

    if embed_query is None:
        embed_query = _default_embedder().embed_query

    if connection is None:
        database_url = get_settings().database_url
        if not database_url:
            raise RuntimeError("DATABASE_URL must be set to search the law articles")
        with connect_database(database_url) as owned_connection:
            return retrieve(query, k, connection=owned_connection, embed_query=embed_query)

    limit = max(k, CANDIDATES_PER_SEARCH)
    exact = find_references(connection, parse_references(query))
    expanded = expand_query(query)
    by_text = full_text_search(connection, expanded, limit)
    by_meaning = vector_search(connection, embed_query(query), limit)
    by_title = title_search(connection, expanded, limit)
    return fuse_rankings(exact, [by_text, by_meaning, by_title], k)


def lookup_articles(
    references: Sequence[ArticleReference], *, connection: Any = None
) -> list[LawArticle]:
    """Fetch articles by law and number, in the order given; unknown ones are skipped.

    The legal report uses it for the articles each topic always needs (e.g. OUG 34/2014
    art. 9 for withdrawal), which search alone doesn't reliably rank first.
    """
    if not references:
        return []
    if connection is None:
        database_url = get_settings().database_url
        if not database_url:
            raise RuntimeError("DATABASE_URL must be set to search the law articles")
        with connect_database(database_url) as owned_connection:
            return lookup_articles(references, connection=owned_connection)
    return find_references(connection, references)
