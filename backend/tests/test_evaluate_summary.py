from app.ai.rag.articles import LawArticle
from app.ai.rag.evaluate_summary import (
    SummaryCase,
    evaluate_summaries,
    load_summary_cases,
    print_summary_results,
)
from app.ai.rag.ingest import load_articles, searchable_articles
from app.ai.rag.retrieval import RetrievedArticle
from app.schemas import TrustCheck

ART_9 = LawArticle("OUG 34/2014", "9", "Dreptul de retragere.", "https://e.test/oug")
ART_6 = LawArticle("OUG 34/2014", "6", "Informații.", "https://e.test/oug")


def search(question: str, k: int) -> list[RetrievedArticle]:
    return [RetrievedArticle(article=ART_6, score=0.5)][:k]


def lookup(references):
    wanted = {(r.law_name, r.article_number) for r in references}
    return [a for a in (ART_9,) if (a.law_name, a.article_number) in wanted]


def test_cases_cover_every_seller_kind_and_cite_stored_articles():
    cases = load_summary_cases()
    stored = {(a.law_name, a.article_number) for a in searchable_articles(load_articles())}

    assert len(cases) >= 10
    assert {case.kind for case in cases} == {"trader", "private", "unknown"}
    assert {case.language for case in cases} == {"ro", "en"}
    for case in cases:
        assert case.expected, case.name
        for section, expected in case.expected.items():
            assert expected <= stored, (case.name, section)
            if section.startswith("warning:"):
                failed = {check.id for check in case.failed_checks}
                assert section.removeprefix("warning:") in failed, case.name


def test_evaluate_summaries_counts_given_and_cited_sections(capsys):
    case = SummaryCase(
        name="Shop",
        kind="trader",
        language="ro",
        failed_checks=(TrustCheck(id="return_policy", passed=False, message="No policy."),),
        expected={
            "withdrawal": frozenset({("OUG 34/2014", "9")}),
            "warning:return_policy": frozenset({("OUG 34/2014", "6")}),
            "guarantee": frozenset({("OUG 140/2021", "9")}),
        },
    )

    def write(system: str, user: str) -> str:
        # ART_9 is pinned first, ART_6 comes from search: [1] and [2].
        return "[withdrawal]\n- 14 zile [1].\n[warning:return_policy]\n- Informații [1]."

    [withdrawal, warning, guarantee] = evaluate_summaries(
        [case], search=search, lookup=lookup, write_summary=write
    )

    assert withdrawal.given and withdrawal.cited_hit
    assert warning.given and not warning.cited_hit
    assert not guarantee.given and guarantee.cited == []
    print_summary_results([withdrawal, warning, guarantee])
    output = capsys.readouterr().out
    assert "Given: 2/3" in output
    assert "Cited: 1/3" in output


def test_without_the_llm_only_the_given_articles_are_counted():
    [result] = evaluate_summaries(
        [
            SummaryCase(
                name="Shop",
                kind="trader",
                language="ro",
                failed_checks=(),
                expected={"withdrawal": frozenset({("OUG 34/2014", "9")})},
            )
        ],
        search=search,
        lookup=lookup,
        write_summary=None,
    )

    assert result.given
    assert result.cited is None
