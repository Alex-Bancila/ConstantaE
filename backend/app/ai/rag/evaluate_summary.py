"""Measures whether each part of the legal report cites the right articles (owner: Lucas).

Run from the backend folder, after `python -m app.ai.rag.ingest`:

    python -m app.ai.rag.evaluate_summary          # the full report (needs LLM_API_KEY)
    python -m app.ai.rag.evaluate_summary --no-llm # free: only the articles the LLM gets

The cases are in tests/data/legal_summary_cases.json: a page (seller type, failed
checks, language) and, for some sections, the articles it should cite (any one counts).
Two numbers are printed, counted per section:

- given: an expected article is among the articles the LLM is shown;
- cited: the section's claims cite an expected article.

Every claim in the report cites at least one article by construction (see report.py),
so there is no separate count of uncited claims.
"""

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.ai.rag.report import (
    Lookup,
    Search,
    WriteSummary,
    build_report,
    build_topics,
    gather_topic_articles,
    seller_kind,
)
from app.config import get_settings
from app.schemas import Language, LegalReport, PageData, SellerKind, TrustCheck

CASES_FILE = Path(__file__).resolve().parents[3] / "tests" / "data" / "legal_summary_cases.json"

Article = tuple[str, str]  # (law, article number)


@dataclass(frozen=True)
class SummaryCase:
    name: str
    kind: SellerKind
    language: Language
    failed_checks: tuple[TrustCheck, ...]
    expected: dict[str, frozenset[Article]]  # section -> any one of these


@dataclass(frozen=True)
class SectionResult:
    case: str
    section: str
    expected: frozenset[Article]
    given: bool
    cited: list[Article] | None  # None when the LLM was not run

    @property
    def cited_hit(self) -> bool:
        return self.cited is not None and any(item in self.expected for item in self.cited)


def load_summary_cases(path: Path = CASES_FILE) -> list[SummaryCase]:
    cases = []
    for item in json.loads(path.read_text(encoding="utf-8")):
        page = PageData(url="https://case.test", seller_type=item["sellerType"])
        cases.append(
            SummaryCase(
                name=item["name"],
                kind=seller_kind(page),
                language=item["language"],
                failed_checks=tuple(
                    TrustCheck(id=c["id"], passed=False, message=c["message"])
                    for c in item["failedChecks"]
                ),
                expected={
                    section: frozenset((e["law"], e["article"]) for e in articles)
                    for section, articles in item["expected"].items()
                },
            )
        )
    return cases


def cited_by_section(report: LegalReport) -> dict[str, list[Article]]:
    sections: dict[str, list[Article]] = {}
    claims = [
        (name, claim)
        for name in ("withdrawal", "guarantee", "complaints")
        for claim in getattr(report.rights, name)
    ]
    claims += [(f"warning:{warning.check_id}", warning) for warning in report.warnings]
    for section, claim in claims:
        sections.setdefault(section, []).extend(
            (c.law, c.article.removeprefix("Art. ")) for c in claim.citations
        )
    return sections


def evaluate_summaries(
    cases: Sequence[SummaryCase],
    search: Search,
    lookup: Lookup,
    write_summary: WriteSummary | None,
) -> list[SectionResult]:
    results = []
    for case in cases:
        topics = build_topics(case.kind, case.failed_checks)
        given = {
            (a.law_name, a.article_number) for a in gather_topic_articles(topics, search, lookup)
        }
        cited = None
        if write_summary is not None:
            report = build_report(
                case.failed_checks,
                search=search,
                write_summary=write_summary,
                lookup=lookup,
                kind=case.kind,
                language=case.language,
            )
            cited = cited_by_section(report)
        for section, expected in case.expected.items():
            results.append(
                SectionResult(
                    case=case.name,
                    section=section,
                    expected=expected,
                    given=bool(expected & given),
                    cited=None if cited is None else cited.get(section, []),
                )
            )
    return results


def _format(items: Sequence[Article] | None) -> str:
    if items is None:
        return "-"
    return ", ".join(f"{law} art. {article}" for law, article in items) or "nothing"


def print_summary_results(results: Sequence[SectionResult]) -> None:
    for result in results:
        print(f"{result.case} / {result.section}")
        given = "ok" if result.given else "MISS"
        print(f"    expected: {_format(sorted(result.expected))}  given: {given}")
        if result.cited is not None:
            mark = "ok" if result.cited_hit else "MISS"
            print(f"    cited:    {_format(result.cited)}  [{mark}]")

    total = len(results)
    print()
    print(f"Given: {sum(r.given for r in results)}/{total} sections get an expected article")
    if results and results[0].cited is not None:
        print(
            f"Cited: {sum(r.cited_hit for r in results)}/{total} sections cite an expected article"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-llm", action="store_true", help="skip the LLM")
    args = parser.parse_args()

    from app.ai.rag.retrieval import lookup_articles, retrieve

    summarize = None
    if not args.no_llm:
        if not get_settings().llm_api_key:
            parser.error("LLM_API_KEY is not set; set it in .env or use --no-llm")
        from app.ai.rag.llm import write_summary as summarize

    results = evaluate_summaries(
        load_summary_cases(), search=retrieve, lookup=lookup_articles, write_summary=summarize
    )
    print_summary_results(results)


if __name__ == "__main__":
    main()
