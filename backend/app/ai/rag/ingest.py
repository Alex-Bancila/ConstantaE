"""Loads the law texts, embeds each article and stores it in Postgres + pgvector (owner: Lucas).

Run from the backend folder:  python -m app.ai.rag.ingest
"""

import re
from pathlib import Path

from app.ai.rag.articles import LawArticle, split_articles
from app.ai.rag.database import (
    connect_database,
    delete_missing_articles,
    ensure_schema,
    upsert_articles,
)
from app.ai.rag.embeddings import ArticleEmbedder
from app.config import get_settings

LAWS_DIR = Path(__file__).resolve().parents[3] / "data" / "laws"
LAW_SOURCES = {
    "og-21-1992": {
        "law_name": "OG 21/1992",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/269119",
        "article_numbers": {str(number) for number in range(1, 70)}
        | {
            "9^1",
            "9^2",
            "9^3",
            "9^4",
            "9^5",
            "9^6",
            "9^7",
            "9^8",
            "9^9",
            "9^10",
            "9^11",
            "39^1",
            "58^1",
        },
    },
    "oug-34-2014": {
        "law_name": "OUG 34/2014",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/257171",
        "article_numbers": {str(number) for number in range(1, 33)} | {"6^1"},
    },
    "oug-140-2021": {
        "law_name": "OUG 140/2021",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/250044",
        "article_numbers": {str(number) for number in range(1, 21)},
    },
    "legea-193-2000": {
        "law_name": "Legea 193/2000",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/140214",
        # Not "Articolul IV" and "V": they are OUG 58/2022 articles quoted in a note.
        "article_numbers": {str(number) for number in range(1, 18)} | {"13^1", "17^1"},
        # The annex is the list of clauses considered unfair, which is the law itself.
        "search_annexes": True,
    },
    "legea-365-2002": {
        "law_name": "Legea 365/2002",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/77218",
        "article_numbers": {str(number) for number in range(1, 33)},
    },
    # Only the sale chapter, for private sellers: consumer law doesn't apply to them,
    # the Civil Code does. Of it, only the seller's duties and the guarantee against
    # hidden defects are stored, so the rest of the chapter (real estate, buy-back
    # pacts...) doesn't compete with the consumer laws in search.
    "codul-civil": {
        "law_name": "Codul civil",
        "source_url": "https://legislatie.just.ro/Public/DetaliiDocumentAfis/309285",
        "article_numbers": None,
        "stored_articles": {"1650", "1672", "1707", "1708", "1709", "1710", "1714"},
    },
}
# Laws whose annexes are stored for search (see searchable_articles).
LAWS_WITH_SEARCHABLE_ANNEXES = {
    metadata["law_name"] for metadata in LAW_SOURCES.values() if metadata.get("search_annexes")
}
# Laws of which only some articles are stored for search.
STORED_ARTICLES = {
    metadata["law_name"]: metadata["stored_articles"]
    for metadata in LAW_SOURCES.values()
    if metadata.get("stored_articles")
}
# "Abrogat." / "Abrogată." : a repealed article keeps its heading in the consolidated text.
_REPEALED = re.compile(r"^Abrogat[ăa]?\.", re.IGNORECASE)


def load_articles() -> list[LawArticle]:
    files = sorted(LAWS_DIR.glob("*.txt"))
    if not files:
        print(f"No law texts found in {LAWS_DIR}. See data/laws/README.md.")
        return []

    articles: list[LawArticle] = []
    for path in files:
        metadata = LAW_SOURCES.get(path.stem)
        if metadata is None:
            raise ValueError(f"No source metadata configured for {path.name}")
        articles.extend(
            split_articles(
                path.read_text(encoding="utf-8"),
                law_name=metadata["law_name"],
                source_url=metadata["source_url"],
                article_numbers=metadata["article_numbers"],
            )
        )
    return articles


def searchable_articles(articles: list[LawArticle]) -> list[LawArticle]:
    """The articles to store for search: no repealed articles, and annexes only for
    the laws in LAWS_WITH_SEARCHABLE_ANNEXES.

    The OUG 34/2014 annex is the model withdrawal form. It matches almost every
    question about returns and pushed the articles themselves out of the top results:
    with it, the evaluation set found the expected article for 2/10 questions instead
    of 3/10 (Art. 14 dropped out for "who pays for the return"). The chunker still
    splits it off, so it no longer pollutes Art. 32. The Legea 193/2000 annex, on the
    other hand, is the list of unfair clauses, so it is stored.

    A repealed article is only "Abrogat." and a note saying by what; it can't answer
    anything and would only take a place in the results. Laws in STORED_ARTICLES keep
    only the listed articles.
    """
    return [
        article
        for article in articles
        if (
            article.article_number[:1].isdigit() or article.law_name in LAWS_WITH_SEARCHABLE_ANNEXES
        )
        and not _REPEALED.match(article.text)
        and article.article_number
        in STORED_ARTICLES.get(article.law_name, {article.article_number})
    ]


def main() -> None:
    articles = searchable_articles(load_articles())
    if not articles:
        return

    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError("DATABASE_URL must be set to ingest law articles")

    embedder = ArticleEmbedder()
    embeddings = embedder.embed(articles)
    with connect_database(database_url) as connection:
        ensure_schema(connection, embedder.dimensions)
        upsert_articles(connection, articles, embeddings)
        delete_missing_articles(connection, articles)
    print(f"Stored {len(articles)} law articles in law_chunks")


if __name__ == "__main__":
    main()
