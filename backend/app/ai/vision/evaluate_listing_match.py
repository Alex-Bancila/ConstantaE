"""Measures listing-photo match accuracy on labeled cases (owner: Rareș, issue #103).

Run from the backend folder, with LLM_API_KEY set in .env:

    python -m app.ai.vision.evaluate_listing_match

It reads tests/data/listing_match_cases.json (10 local images with the expected
matchesTitle / isStockOrCatalogue answers), sends each image with its title in one
vision call per case, and prints accuracy plus the measured time per call. Token
usage for a single call is written down in docs/listing-match.md.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from app.ai.vision import listing_match
from app.config import REPO_ROOT, get_settings

CASES_FILE = Path(__file__).resolve().parents[3] / "tests" / "data" / "listing_match_cases.json"


@dataclass(frozen=True)
class Case:
    image: Path
    title: str
    expected_match: bool
    expected_stock: bool


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for item in raw:
        cases.append(
            Case(
                image=REPO_ROOT / item["image"],
                title=item["title"],
                expected_match=bool(item["expected"]["matchesTitle"]),
                expected_stock=bool(item["expected"]["isStockOrCatalogue"]),
            )
        )
    return cases


def main() -> None:
    if not get_settings().llm_api_key:
        raise SystemExit("LLM_API_KEY is not set; set it in backend/.env to run this script.")

    cases = load_cases()
    match_hits = 0
    stock_hits = 0
    durations: list[float] = []

    for number, case in enumerate(cases, start=1):
        image_bytes = case.image.read_bytes()
        started = time.perf_counter()
        # One image per call here so each case is scored on its own; the production
        # path batches up to MAX_IMAGES photos into a single call.
        verdicts = listing_match.check_photos(case.title, [(str(case.image), image_bytes)])
        durations.append(time.perf_counter() - started)

        verdict = verdicts.get(str(case.image))
        if verdict is None:
            print(f"{number:2}. {case.image.name}: no verdict (call failed or skipped)")
            continue
        match_ok = verdict.matches_title == case.expected_match
        stock_ok = verdict.is_stock_or_catalogue == case.expected_stock
        match_hits += match_ok
        stock_hits += stock_ok
        print(
            f"{number:2}. {case.image.name} ({case.title!r}): "
            f"match={verdict.matches_title} [{'ok' if match_ok else 'MISS'}] "
            f"stock={verdict.is_stock_or_catalogue} [{'ok' if stock_ok else 'MISS'}]"
        )

    total = len(cases)
    print()
    print(f"matchesTitle:       {match_hits}/{total} correct")
    print(f"isStockOrCatalogue: {stock_hits}/{total} correct")
    if durations:
        median = sorted(durations)[len(durations) // 2]
        print(f"time per call:      median {median:.2f} s over {len(durations)} calls")


if __name__ == "__main__":
    main()
