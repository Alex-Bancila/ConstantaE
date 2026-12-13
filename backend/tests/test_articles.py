from app.ai.rag.articles import article_label, split_articles
from app.ai.rag.ingest import load_articles, searchable_articles


def test_split_articles_keeps_paragraphs_and_letters_together():
    articles = split_articles(
        """Preamble
Articolul 1
Titlu
(1) Primul alineat.
a) Prima literă.
b) A doua literă.
Articolul 2
(1) Al doilea articol.
""",
        law_name="Test law",
        source_url="https://example.test/law",
    )

    assert [article.article_number for article in articles] == ["1", "2"]
    assert articles[0].text == "Titlu\n(1) Primul alineat.\na) Prima literă.\nb) A doua literă."
    assert articles[0].law_name == "Test law"
    assert articles[0].source_url == "https://example.test/law"


def test_split_articles_supports_superscript_numbers_and_inline_titles():
    articles = split_articles(
        """Art. 9^1: Drept suplimentar
Conținutul articolului.
Articolul 10
Conținutul următorului articol.
""",
        law_name="Test law",
        source_url="https://example.test/law",
    )

    assert [article.article_number for article in articles] == ["9^1", "10"]
    assert articles[0].text == "Drept suplimentar\nConținutul articolului."


def test_split_articles_can_ignore_quoted_articles_from_an_amendment():
    articles = split_articles(
        """Capitolul VII
Articolul 29
După articolul 17 se introduce:
Articolul 17^1
Textul articolului citat.
""",
        law_name="Test law",
        source_url="https://example.test/law",
        article_numbers={"29"},
    )

    assert [article.article_number for article in articles] == ["29"]
    assert "Articolul 17^1" in articles[0].text


def test_signatures_end_the_last_article_and_the_annex_is_its_own_chunk():
    articles = split_articles(
        """Articolul 32
Abrogări
Textul articolului.
PRIM-MINISTRU
VICTOR-VIOREL PONTA
Contrasemnează:
Ministrul economiei
Anexă
Formular de retragere
ANEXA nr. 2
A doua anexă
""",
        law_name="Test law",
        source_url="https://example.test/law",
    )

    assert [article.article_number for article in articles] == ["32", "Anexa", "Anexa 2"]
    assert articles[0].text == "Abrogări\nTextul articolului."
    assert articles[1].text == "Formular de retragere"
    assert articles[2].text == "A doua anexă"


def test_article_label_names_annexes_without_art():
    assert article_label("9^1") == "Art. 9^1"
    assert article_label("Anexa") == "Anexa"


EXPECTED_ARTICLES = {
    "OG 21/1992": (
        [str(n) for n in range(1, 10)]
        + [f"9^{n}" for n in range(1, 12)]
        + [str(n) for n in range(10, 40)]
        + ["39^1"]
        + [str(n) for n in range(40, 59)]
        + ["58^1"]
        + [str(n) for n in range(59, 70)]
    ),
    "OUG 34/2014": (
        [str(n) for n in range(1, 7)] + ["6^1"] + [str(n) for n in range(7, 33)] + ["Anexa"]
    ),
}


def test_real_law_files_split_into_exactly_the_expected_articles():
    articles = load_articles()

    for law, expected in EXPECTED_ARTICLES.items():
        found = [a.article_number for a in articles if a.law_name == law]
        assert found == expected, law
    assert not [a for a in articles if "PRIM-MINISTRU" in a.text]
    withdrawal_form = next(a for a in articles if a.article_number == "Anexa")
    assert "Model de formular de retragere" in withdrawal_form.text


def test_annexes_are_split_off_but_not_stored_for_search():
    searchable = searchable_articles(load_articles())

    oug = [a.article_number for a in searchable if a.law_name == "OUG 34/2014"]
    assert oug == [n for n in EXPECTED_ARTICLES["OUG 34/2014"] if n != "Anexa"]
    og = [a.article_number for a in searchable if a.law_name == "OG 21/1992"]
    assert og == EXPECTED_ARTICLES["OG 21/1992"]
