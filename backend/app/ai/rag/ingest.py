"""Loads the law texts, embeds each article and stores it in Postgres + pgvector (owner: Lucas).

Run from the backend folder:  python -m app.ai.rag.ingest
"""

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
}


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
    """The articles to store for search: everything except annexes.

    The OUG 34/2014 annex is the model withdrawal form. It matches almost every
    question about returns and pushed the articles themselves out of the top results:
    with it, the evaluation set found the expected article for 2/10 questions instead
    of 3/10 (Art. 14 dropped out for "who pays for the return"). The chunker still
    splits it off, so it no longer pollutes Art. 32.
    """
    return [article for article in articles if article.article_number[:1].isdigit()]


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
