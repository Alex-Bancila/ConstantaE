"""Measures how well the terms check finds illegal clauses (owner: Lucas).

Run from the backend folder, after `python -m app.ai.rag.ingest`, with LLM_API_KEY set:

    python -m app.ai.rag.evaluate_terms                   # Ovidiu's set, qa/terms/cases.json
    python -m app.ai.rag.evaluate_terms path/to/cases.json

A case is a return-policy or terms text and the clauses it should flag:

    {"name": "...", "language": "ro", "text": "...",
     "expected": [{"quote": "Nu acceptăm retururi.",
                   "articles": [{"law": "OUG 34/2014", "article": "9"}]}]}

`expected` is empty for a clean text. A flag matches an expected clause when one quote
contains the other (ignoring case and spacing). Printed:

- found: expected clauses that were flagged;
- cited: of those, flagged with one of the expected articles;
- false flags: flags that match no expected clause (clean texts must have none).
"""

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.ai.rag.report import Lookup, WriteSummary
from app.ai.rag.terms import check_terms, comparable_text
from app.config import get_settings
from app.schemas import FlaggedClause, Language

QA_CASES_FILE = Path(__file__).resolve().parents[4] / "qa" / "terms" / "cases.json"

Article = tuple[str, str]


@dataclass(frozen=True)
class ExpectedClause:
    quote: str
    articles: frozenset[Article]


@dataclass(frozen=True)
class TermsCase:
    name: str
    language: Language
    text: str
    expected: tuple[ExpectedClause, ...]


@dataclass(frozen=True)
class TermsResult:
    case: TermsCase
    status: str
    flags: list[FlaggedClause]
    found: int
    cited: int
    false_flags: int


def load_terms_cases(path: Path = QA_CASES_FILE) -> list[TermsCase]:
    return [
        TermsCase(
            name=item["name"],
            language=item.get("language", "ro"),
            text=item["text"],
            expected=tuple(
                ExpectedClause(
                    quote=e["quote"],
                    articles=frozenset((a["law"], a["article"]) for a in e["articles"]),
                )
                for e in item["expected"]
            ),
        )
        for item in json.loads(path.read_text(encoding="utf-8"))
    ]


def _same_clause(a: str, b: str) -> bool:
    a, b = comparable_text(a).rstrip(".;,"), comparable_text(b).rstrip(".;,")
    return a in b or b in a


def _articles(flag: FlaggedClause) -> set[Article]:
    return {(c.law, c.article.removeprefix("Art. ")) for c in flag.citations}


def score(case: TermsCase, flags: Sequence[FlaggedClause]) -> tuple[int, int, int]:
    found = cited = 0
    for expected in case.expected:
        matching = [f for f in flags if _same_clause(f.quote, expected.quote)]
        if matching:
            found += 1
            if any(_articles(f) & expected.articles for f in matching):
                cited += 1
    false_flags = sum(not any(_same_clause(f.quote, e.quote) for e in case.expected) for f in flags)
    return found, cited, false_flags


def evaluate_terms(
    cases: Sequence[TermsCase], lookup: Lookup, write_summary: WriteSummary
) -> list[TermsResult]:
    results = []
    for case in cases:
        terms = check_terms(
            case.text, write_summary, lookup=lookup, kind="trader", language=case.language
        )
        found, cited, false_flags = score(case, terms.clauses)
        results.append(
            TermsResult(case, terms.status, list(terms.clauses), found, cited, false_flags)
        )
    return results


def print_terms_results(results: Sequence[TermsResult]) -> None:
    for result in results:
        expected = len(result.case.expected)
        print(
            f"{result.case.name}: {result.status}, found {result.found}/{expected}, "
            f"cited {result.cited}/{expected}, false flags {result.false_flags}"
        )
        for flag in result.flags:
            articles = ", ".join(f"{c.law} {c.article}" for c in flag.citations)
            print(f"    flagged: {flag.quote[:80]!r} ({articles})")

    expected = sum(len(r.case.expected) for r in results)
    clean = [r for r in results if not r.case.expected]
    print()
    print(f"Found:       {sum(r.found for r in results)}/{expected} illegal clauses")
    print(f"Cited:       {sum(r.cited for r in results)}/{expected} with an expected article")
    print(f"False flags: {sum(r.false_flags for r in results)}")
    print(f"Clean texts: {sum(r.false_flags == 0 for r in clean)}/{len(clean)} with no flag")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", nargs="?", type=Path, default=QA_CASES_FILE)
    args = parser.parse_args()
    if not args.cases.exists():
        parser.error(f"{args.cases} does not exist (Ovidiu's set is #106)")
    if not get_settings().llm_api_key:
        parser.error("LLM_API_KEY is not set; set it in .env")

    from app.ai.rag.llm import write_summary
    from app.ai.rag.retrieval import lookup_articles

    results = evaluate_terms(load_terms_cases(args.cases), lookup_articles, write_summary)
    print_terms_results(results)


if __name__ == "__main__":
    main()
