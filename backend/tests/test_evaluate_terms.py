import json

from app.ai.rag.articles import LawArticle
from app.ai.rag.evaluate_terms import (
    evaluate_terms,
    load_terms_cases,
    print_terms_results,
)

ART_9 = LawArticle("OUG 34/2014", "9", "14 zile.", "https://e.test")
ART_12 = LawArticle("OUG 140/2021", "12", "Fără costuri.", "https://e.test")

CASES = [
    {
        "name": "Short withdrawal and paid repairs",
        "text": "Returul se face în 7 zile de la livrare. Reparațiile se plătesc de client.",
        "expected": [
            {
                "quote": "Returul se face în 7 zile de la livrare.",
                "articles": [{"law": "OUG 34/2014", "article": "9"}],
            },
            {
                "quote": "Reparațiile se plătesc de client.",
                "articles": [{"law": "OUG 140/2021", "article": "12"}],
            },
        ],
    },
    {
        "name": "Clean",
        "language": "en",
        "text": "Ai 30 de zile să returnezi orice produs, iar transportul este gratuit.",
        "expected": [],
    },
]


def lookup(references):
    return [ART_9, ART_12]


def write(system: str, user: str) -> str:
    if "7 zile" in user:
        # Finds the first clause with the right article, misses the second.
        return "[clauza]\ncitat: Returul se face în 7 zile de la livrare.\nexplicație: X [1]."
    # Flags a clause in a clean text.
    return "[clauza]\ncitat: Ai 30 de zile să returnezi orice produs\nexplicație: X [2]."


def test_terms_evaluation_counts_found_cited_and_false_flags(tmp_path, capsys):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(CASES, ensure_ascii=False), encoding="utf-8")

    cases = load_terms_cases(path)
    [flagged, clean] = evaluate_terms(cases, lookup, write)

    assert cases[1].language == "en"
    assert (flagged.found, flagged.cited, flagged.false_flags) == (1, 1, 0)
    assert (clean.found, clean.false_flags) == (0, 1)
    print_terms_results([flagged, clean])
    output = capsys.readouterr().out
    assert "Found:       1/2" in output
    assert "Clean texts: 0/1" in output
