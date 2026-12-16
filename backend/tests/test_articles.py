from app.ai.rag.articles import LawArticle, article_label, split_articles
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
    "OUG 140/2021": [str(n) for n in range(1, 21)],
    "Legea 193/2000": (
        [str(n) for n in range(1, 14)] + ["13^1", "14", "15", "16", "17", "17^1", "Anexa"]
    ),
    "Legea 365/2002": [str(n) for n in range(1, 33)],
    "Codul civil": [str(n) for n in range(1650, 1763)],
}
STORED_CIVIL_CODE = ["1650", "1672", "1707", "1708", "1709", "1710", "1714"]
# Repealed: only "Abrogat." and a note are left of them.
REPEALED_ARTICLES = {
    "OG 21/1992": {"53"},
    "OUG 34/2014": {"19"},
    "Legea 365/2002": {"12", "13", "14", "15", "24", "25", "26", "27", "28", "29"},
}


def test_real_law_files_split_into_exactly_the_expected_articles():
    articles = load_articles()

    for law, expected in EXPECTED_ARTICLES.items():
        found = [a.article_number for a in articles if a.law_name == law]
        assert found == expected, law
    assert not [a for a in articles if "PRIM-MINISTRU" in a.text]
    withdrawal_form = next(
        a for a in articles if a.law_name == "OUG 34/2014" and a.article_number == "Anexa"
    )
    assert "Model de formular de retragere" in withdrawal_form.text
    unfair_terms = next(
        a for a in articles if a.law_name == "Legea 193/2000" and a.article_number == "Anexa"
    )
    assert "clauzele considerate ca fiind abuzive" in unfair_terms.text
    # The OUG 58/2022 articles quoted in a note stay inside Art. 16, not as articles.
    assert not [a for a in articles if a.article_number in {"IV", "V"}]


def test_only_the_unfair_terms_annex_is_stored_and_repealed_articles_are_not():
    searchable = searchable_articles(load_articles())

    for law, expected in EXPECTED_ARTICLES.items():
        stored = [a.article_number for a in searchable if a.law_name == law]
        kept = [
            n
            for n in expected
            if n not in REPEALED_ARTICLES.get(law, set())
            and (n != "Anexa" or law == "Legea 193/2000")
            and (law != "Codul civil" or n in STORED_CIVIL_CODE)
        ]
        assert stored == kept, law


def test_civil_code_numbers_with_a_thousands_dot_are_stored_without_it():
    articles = split_articles(
        "Articolul 1.707\nCondiții\nTextul.\nArticolul 1.708\nAlt text.\n",
        law_name="Codul civil",
        source_url="https://example.test/law",
    )

    assert [a.article_number for a in articles] == ["1707", "1708"]
    assert articles[0].text == "Condiții\nTextul."


def test_repealed_articles_are_left_out_of_search():
    articles = [
        LawArticle("Test law", "1", "Textul articolului.", "https://example.test/law"),
        LawArticle("Test law", "2", "Abrogat.\n(la 01-01-2020, abrogat de ...)", "x"),
        LawArticle("Test law", "3", "Abrogată.", "x"),
    ]

    assert [a.article_number for a in searchable_articles(articles)] == ["1"]
