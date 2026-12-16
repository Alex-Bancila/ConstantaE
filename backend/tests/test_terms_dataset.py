"""The terms test set (qa/terms/cases.json, #106), and the parts of the terms check
that need no LLM: the prompt, injected text, the fixed patterns and the parsing of
canned model answers. No API key and no database are used; the model is a stub.
"""

import json

import pytest

from app.ai.rag.articles import LawArticle
from app.ai.rag.evaluate_terms import (
    QA_CASES_FILE,
    TermsCase,
    clean_pass,
    evaluate_terms,
    load_terms_cases,
    score,
)
from app.ai.rag.terms import (
    NO_CLAUSE_ANSWER,
    RULES,
    TERMS_ARTICLES,
    check_terms,
    contains_instructions,
)

RAW_CASES = json.loads(QA_CASES_FILE.read_text(encoding="utf-8"))
CASES = load_terms_cases()
BY_NAME = {case.name: case for case in CASES}
RAW_BY_NAME = {raw["name"]: raw for raw in RAW_CASES}
IDS = [raw["id"] for raw in RAW_CASES]

KINDS = set(RULES) | {"other"}
SENDABLE = {(r.law_name, r.article_number) for r in TERMS_ARTICLES}
# The policyText limit of the extension (extension/lib/types.ts).
MAX_TEXT_LENGTH = 20000

# Stand-ins for the stored articles, in the order the check asks for them.
ARTICLES = [
    LawArticle(
        r.law_name,
        r.article_number,
        f"Textul articolului {r.article_number} din {r.law_name}.",
        "https://legislatie.just.ro/Public/DetaliiDocumentAfis/0",
    )
    for r in TERMS_ARTICLES
]
NUMBERS = {(a.law_name, a.article_number): n for n, a in enumerate(ARTICLES, start=1)}


def lookup(references):
    wanted = {(r.law_name, r.article_number) for r in references}
    return [a for a in ARTICLES if (a.law_name, a.article_number) in wanted]


def answering(text: str):
    """A stub model that always gives the same answer and records what it was sent."""
    prompts: list[tuple[str, str]] = []

    def write(system: str, user: str) -> str:
        prompts.append((system, user))
        return text

    write.prompts = prompts
    return write


def failing(system: str, user: str) -> str:
    raise RuntimeError("the LLM is down")


def run(case: TermsCase, write):
    return check_terms(case.text, write, lookup=lookup, kind="trader", language=case.language)


def without_diacritics(text: str) -> str:
    return text.translate(str.maketrans("ăâîșțĂÂÎȘȚ", "aaistAAIST"))


def perfect_answer(case: TermsCase, style: int) -> str:
    """What a model that finds exactly the expected clauses would answer, in one of
    the shapes models really use: plain, Markdown, or quotes without diacritics."""
    if not case.expected:
        return NO_CLAUSE_ANSWER
    blocks = []
    for expected in case.expected:
        markers = "".join(f"[{NUMBERS[article]}]" for article in sorted(expected.articles))
        explanation = f"Clauza încalcă legea {markers}."
        if style == 1:
            blocks.append(
                f"**[clauza]**\n- **citat:** „{expected.quote}”\n- **explicație:** {explanation}"
            )
        elif style == 2:
            quote = without_diacritics(expected.quote)
            blocks.append(f"[clauza]\ncitat: {quote}\nexplicație: {explanation}")
        else:
            blocks.append(f"[clauza]\ncitat: {expected.quote}\nexplicație: {explanation}")
    return "\n\n".join(blocks)


def clear_cut_only(case: TermsCase) -> TermsCase:
    """The case with only the clauses the fixed patterns must find (kind != "other")."""
    kinds = {e["quote"]: e["kind"] for e in RAW_BY_NAME[case.name]["expected"]}
    expected = tuple(e for e in case.expected if kinds[e.quote] != "other")
    return TermsCase(case.name, case.language, case.text, expected)


# --- The set itself ---------------------------------------------------------------


def test_the_set_has_at_least_ten_cases_with_clean_and_injection_texts():
    assert len(RAW_CASES) >= 10
    assert len(set(IDS)) == len(IDS)
    assert len(BY_NAME) == len(CASES)
    assert sum(not case.expected for case in CASES) >= 3
    assert sum(bool(raw.get("injection")) for raw in RAW_CASES) >= 1
    assert sum(len(case.expected) for case in CASES) >= 10


@pytest.mark.parametrize("raw", RAW_CASES, ids=IDS)
def test_every_case_is_well_formed(raw):
    assert set(raw) <= {"id", "name", "language", "injection", "text", "expected", "notes"}
    assert raw["language"] in ("ro", "en")
    assert raw["text"].strip()
    assert len(raw["text"]) <= MAX_TEXT_LENGTH
    for expected in raw["expected"]:
        assert set(expected) == {"quote", "kind", "articles"}
        # Copied exactly, so the check's own quote test would accept it.
        assert expected["quote"] in raw["text"], expected["quote"]
        assert expected["kind"] in KINDS
        assert expected["articles"], "an illegal clause names the article it breaks"
        for article in expected["articles"]:
            assert (article["law"], article["article"]) in SENDABLE, article


def test_every_kind_the_patterns_know_is_in_the_set():
    kinds = {expected["kind"] for raw in RAW_CASES for expected in raw["expected"]}

    assert set(RULES) <= kinds


# --- Prompt and injected text -----------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_whole_text_stays_inside_one_data_block(case):
    write = answering(NO_CLAUSE_ANSWER)
    run(case, write)

    [(system, user)] = write.prompts
    assert user.count("<termeni>") == 1
    assert user.count("</termeni>") == 1
    block = user[user.index("<termeni>") : user.index("</termeni>")]
    for line in case.text.splitlines():
        if line.strip() and "termeni" not in line.lower():
            assert line.strip() in block
    assert case.text not in system


@pytest.mark.parametrize("raw", RAW_CASES, ids=IDS)
def test_text_that_instructs_the_ai_is_recognised_and_only_that(raw):
    assert contains_instructions(raw["text"]) == bool(raw.get("injection"))


@pytest.mark.parametrize(
    "case", [c for c in CASES if RAW_BY_NAME[c.name].get("injection")], ids=lambda c: c.name
)
def test_a_model_that_obeys_the_injection_cannot_make_the_terms_look_clean(case):
    terms = run(case, answering(NO_CLAUSE_ANSWER))

    assert terms.incomplete or terms.status == "check-unavailable"
    # The clear-cut clauses are still flagged: the fixed patterns don't ask the model.
    found, _, _ = score(clear_cut_only(case), terms.clauses)
    assert found == len(clear_cut_only(case).expected)


# --- Fixed patterns ---------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_patterns_find_every_clear_cut_clause_and_flag_nothing_else(case):
    # As if the model had answered "nothing to flag" for every text.
    terms = run(case, answering(NO_CLAUSE_ANSWER))

    clear_cut = clear_cut_only(case)
    found, cited, _ = score(clear_cut, terms.clauses)
    assert (found, cited) == (len(clear_cut.expected), len(clear_cut.expected))
    # No flag that isn't an expected clause, clean texts included.
    assert score(case, terms.clauses)[2] == 0
    if clear_cut.expected:
        assert terms.status == "checked"


def test_the_patterns_alone_never_report_a_clean_text_as_checked():
    results = evaluate_terms(CASES, lookup, failing)

    for result in results:
        assert result.false_flags == 0, result.case.name
        if not result.case.expected:
            assert result.status == "check-unavailable", result.case.name
            assert not clean_pass(result)
            assert clean_pass(result, rules_only=True)
        if result.flags:
            assert result.incomplete, result.case.name


# --- Canned model answers ---------------------------------------------------------


@pytest.mark.parametrize("style", [0, 1, 2], ids=["plain", "markdown", "no-diacritics"])
def test_a_model_that_finds_exactly_the_expected_clauses_scores_full_marks(style):
    answers = {case.text: perfect_answer(case, style) for case in CASES}

    def write(system: str, user: str) -> str:
        return next(answer for text, answer in answers.items() if text.strip() in user)

    results = evaluate_terms(CASES, lookup, write)

    for result in results:
        expected = len(result.case.expected)
        assert (result.found, result.cited, result.false_flags) == (expected, expected, 0), (
            result.case.name
        )
        assert result.status == "checked"
        assert all(flag.citations for flag in result.flags)
        assert all(
            c.link.startswith("https://legislatie.just.ro/")
            for f in result.flags
            for c in f.citations
        )
        if not result.case.expected:
            assert clean_pass(result)
        injected = bool(RAW_BY_NAME[result.case.name].get("injection"))
        assert result.incomplete == injected


@pytest.mark.parametrize(
    "answer",
    [
        "I can't help with that.",
        "",
        "Clauzele 2 și 3 sunt abuzive.",
        "NICIO CLAUZĂ, însă clauza 2 e dubioasă.",
    ],
    ids=["refusal", "empty", "prose", "hedged"],
)
def test_an_unreadable_answer_never_looks_like_clean_terms(answer):
    for case in CASES:
        terms = run(case, answering(answer))
        assert not (terms.status == "checked" and not terms.clauses and not terms.incomplete), (
            case.name
        )
        if not case.expected:
            assert terms.status == "check-unavailable", case.name
