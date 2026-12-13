"""Plain-language summary of the photo check for a whole listing (owner: Rareș).

Turns the per-image results the detector already produced (ai_probability and the
signals: model score, C2PA content credentials, EXIF, the listing-match signals from
issue #103, and the photo-reuse signal from issue #104) into one short verdict, in the
user's language. It invents no new facts: every sentence is derived from the signals
and scores that are already in the response.

Mock mode returns a fixed sentence so the extension can be built before the real
models exist.
"""

from __future__ import annotations

from app.ai.vision.detector import (
    DOWNLOAD_FAILED_SIGNAL,
    INVALID_IMAGE_SIGNAL,
)
from app.schemas import ImageResult, Language

# An image at or above this probability is called "likely AI-generated"; at or below
# LIKELY_REAL it is called "likely a real photo". Between the two it is "uncertain".
LIKELY_AI_THRESHOLD = 0.70
LIKELY_REAL_THRESHOLD = 0.30

# Prefix the detector uses for an image whose analysis crashed (app.services.analysis).
IMAGE_FAILED_SIGNAL = "Image analysis failed"
_FAILURE_PREFIXES = (DOWNLOAD_FAILED_SIGNAL, INVALID_IMAGE_SIGNAL, IMAGE_FAILED_SIGNAL)

# Substrings that mark a signal as proof of AI generation. These match the exact
# strings the detector writes, so the summary never invents a verdict the signals
# don't support.
_C2PA_AI_SIGNAL = "C2PA content credentials indicate AI generation"
_EXIF_AI_SIGNAL = "EXIF Software names AI tool"

# Listing-match signals (issue #103), written by app.ai.vision.listing_match.
_MISMATCH_SIGNAL = "Photo does not match the listing title"
_STOCK_SIGNAL = "Looks like a stock or catalogue photo"

# Photo-reuse signal (issue #104), written by app.ai.vision.reuse via app.services.analysis.
_REUSE_SIGNAL = "This photo also appears in"

MOCK_PHOTO_SUMMARY: dict[Language, str] = {
    "ro": "[MOCK] Rezumat al verificării fotografiilor: date de test, nu o analiză reală.",
    "en": "[MOCK] Photo check summary: placeholder data, not a real analysis.",
}


def _is_failed(image: ImageResult) -> bool:
    return any(
        signal.startswith(prefix) for signal in image.signals for prefix in _FAILURE_PREFIXES
    )


def _has_signal(image: ImageResult, needle: str) -> bool:
    return any(needle in signal for signal in image.signals)


def mock_summary(language: Language) -> str:
    return MOCK_PHOTO_SUMMARY.get(language, MOCK_PHOTO_SUMMARY["en"])


def summarize(images: list[ImageResult], language: Language = "ro") -> str | None:
    """Return a one-to-three-sentence photo verdict, or None when there is nothing to say.

    Built only from the signals and scores already present on each ImageResult.
    """
    if not images:
        return None

    total = len(images)
    scored = [img for img in images if not _is_failed(img)]
    failed = total - len(scored)

    if not scored:
        return _only_failures_text(language, failed)

    ai_proof = [
        img
        for img in scored
        if _has_signal(img, _C2PA_AI_SIGNAL) or _has_signal(img, _EXIF_AI_SIGNAL)
    ]
    likely_ai = [img for img in scored if img.ai_probability >= LIKELY_AI_THRESHOLD]
    likely_real = [img for img in scored if img.ai_probability <= LIKELY_REAL_THRESHOLD]

    sentences = _verdict_sentences(
        language,
        scored=len(scored),
        ai_proof=len(ai_proof),
        likely_ai=len(likely_ai),
        likely_real=len(likely_real),
    )

    # Listing-match findings (issue #103), if any. Kept to one short sentence so the
    # whole summary stays within one to three sentences.
    mismatch = sum(1 for img in scored if _has_signal(img, _MISMATCH_SIGNAL))
    stock = sum(1 for img in scored if _has_signal(img, _STOCK_SIGNAL))

    # Photo-reuse finding (issue #104): photos of this listing seen in other sellers'
    # listings. It is a strong scam signal, so it comes before the listing-match note.
    reused = sum(1 for img in scored if _has_signal(img, _REUSE_SIGNAL))
    reuse_sentence = _reuse_sentence(language, reused=reused)
    if reuse_sentence:
        sentences.append(reuse_sentence)

    match_sentence = _listing_match_sentence(language, mismatch=mismatch, stock=stock)
    if match_sentence:
        sentences.append(match_sentence)

    if failed:
        sentences.append(_failed_tail(language, failed))
    # Never exceed three sentences; the AI verdict and the reuse note come first.
    return " ".join(sentences[:3])


def _reuse_sentence(language: Language, *, reused: int) -> str | None:
    if not reused:
        return None
    if language == "ro":
        if reused == 1:
            return "O fotografie apare și în anunțuri ale altor vânzători."
        return f"{reused} fotografii apar și în anunțuri ale altor vânzători."
    if reused == 1:
        return "One photo also appears in other sellers' listings."
    return f"{reused} photos also appear in other sellers' listings."


def _listing_match_sentence(language: Language, *, mismatch: int, stock: int) -> str | None:
    if not mismatch and not stock:
        return None
    if language == "ro":
        parts = []
        if mismatch:
            parts.append(
                "o fotografie nu pare să arate produsul din titlu"
                if mismatch == 1
                else f"{mismatch} fotografii nu par să arate produsul din titlu"
            )
        if stock:
            parts.append(
                "una pare o fotografie de catalog"
                if stock == 1
                else f"{stock} par fotografii de catalog"
            )
        return f"De asemenea, {' și '.join(parts)}."
    parts = []
    if mismatch:
        parts.append(
            "one photo does not seem to show the product in the title"
            if mismatch == 1
            else f"{mismatch} photos do not seem to show the product in the title"
        )
    if stock:
        parts.append(
            "one looks like a catalogue photo"
            if stock == 1
            else f"{stock} look like catalogue photos"
        )
    return f"Also, {' and '.join(parts)}."


def _verdict_sentences(
    language: Language,
    *,
    scored: int,
    ai_proof: int,
    likely_ai: int,
    likely_real: int,
) -> list[str]:
    if language == "ro":
        return _verdict_ro(
            scored=scored, ai_proof=ai_proof, likely_ai=likely_ai, likely_real=likely_real
        )
    return _verdict_en(
        scored=scored, ai_proof=ai_proof, likely_ai=likely_ai, likely_real=likely_real
    )


def _verdict_en(*, scored: int, ai_proof: int, likely_ai: int, likely_real: int) -> list[str]:
    sentences: list[str] = []
    checked = "photo" if scored == 1 else "photos"
    of_the = f"the {checked}" if scored == 1 else f"the {scored} {checked}"
    if ai_proof:
        subject = (
            "The photo's metadata marks it"
            if scored == 1
            else f"The metadata of {ai_proof} of {of_the} marks them"
        )
        sentences.append(f"{subject} as AI-generated.")
        remaining = scored - ai_proof
        extra_ai = max(likely_ai - ai_proof, 0)
        if extra_ai:
            sentences.append(f"The model also scores {extra_ai} more as likely AI-generated.")
        elif remaining and likely_real >= remaining:
            sentences.append("The rest look like real photos.")
        return sentences

    if scored == 1:
        if likely_ai:
            sentences.append("The photo looks likely AI-generated.")
        elif likely_real:
            sentences.append("The photo looks like a real photo.")
        else:
            sentences.append(
                "The photo is uncertain; it does not clearly look real or AI-generated."
            )
        return sentences

    if likely_ai == scored:
        sentences.append(f"All {scored} {checked} look likely AI-generated.")
    elif likely_ai:
        sentences.append(f"{likely_ai} of {of_the} look likely AI-generated.")
        if likely_real:
            sentences.append(f"{likely_real} look like real photos.")
        else:
            sentences.append("The rest are uncertain.")
    elif likely_real == scored:
        sentences.append(f"All {scored} {checked} look like real photos.")
    elif likely_real:
        sentences.append(
            f"{likely_real} of {of_the} look like real photos; the rest are uncertain."
        )
    else:
        sentences.append(
            f"The {scored} {checked} are uncertain; none clearly look real or AI-generated."
        )
    return sentences


def _verdict_ro(*, scored: int, ai_proof: int, likely_ai: int, likely_real: int) -> list[str]:
    sentences: list[str] = []
    checked = "fotografie" if scored == 1 else "fotografii"
    of_the = f"cea {checked}" if scored == 1 else f"cele {scored} {checked}"
    if ai_proof:
        subject = (
            "Metadatele fotografiei o marchează"
            if scored == 1
            else f"Metadatele a {ai_proof} din {of_the} le marchează"
        )
        sentences.append(
            f"{subject} drept generată de AI."
            if scored == 1
            else f"{subject} drept generate de AI."
        )
        extra_ai = max(likely_ai - ai_proof, 0)
        remaining = scored - ai_proof
        if extra_ai:
            sentences.append(f"Modelul mai dă {extra_ai} ca probabil generate de AI.")
        elif remaining and likely_real >= remaining:
            sentences.append("Restul par fotografii reale.")
        return sentences

    if scored == 1:
        if likely_ai:
            sentences.append("Fotografia pare probabil generată de AI.")
        elif likely_real:
            sentences.append("Fotografia pare o fotografie reală.")
        else:
            sentences.append("Fotografia este incertă; nu pare clar reală sau generată de AI.")
        return sentences

    if likely_ai == scored:
        sentences.append(f"Toate {of_the} par probabil generate de AI.")
    elif likely_ai:
        sentences.append(f"{likely_ai} din {of_the} par probabil generate de AI.")
        if likely_real:
            sentences.append(f"{likely_real} par fotografii reale.")
        else:
            sentences.append("Restul sunt incerte.")
    elif likely_real == scored:
        sentences.append(f"Toate {of_the} par fotografii reale.")
    elif likely_real:
        sentences.append(f"{likely_real} din {of_the} par fotografii reale; restul sunt incerte.")
    else:
        sentences.append(
            f"{of_the.capitalize()} sunt incerte; niciuna nu pare clar reală sau generată de AI."
        )
    return sentences


def _failed_tail(language: Language, failed: int) -> str:
    if language == "ro":
        word = "o fotografie" if failed == 1 else f"{failed} fotografii"
        return (
            f"{word.capitalize()} nu a putut fi verificată."
            if failed == 1
            else f"{word.capitalize()} nu au putut fi verificate."
        )
    word = "One photo" if failed == 1 else f"{failed} photos"
    verb = "could not be checked."
    return f"{word} {verb}"


def _only_failures_text(language: Language, failed: int) -> str:
    if language == "ro":
        if failed == 1:
            return "Fotografia nu a putut fi verificată."
        return f"Niciuna dintre cele {failed} fotografii nu a putut fi verificată."
    if failed == 1:
        return "The photo could not be checked."
    return f"None of the {failed} photos could be checked."
