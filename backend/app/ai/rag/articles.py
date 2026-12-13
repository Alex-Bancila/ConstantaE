"""Split consolidated law texts into article records (owner: Lucas)."""

import re
from dataclasses import dataclass

from app.ai.rag.text import normalize_diacritics

_ARTICLE_HEADING = re.compile(
    r"(?m)^[ \t]*(?:Articolul|Art\.)[ \t]+"
    r"(?P<number>\d+(?:\.\d{3})*(?:\^\d+)?)(?:[ \t]*:[ \t]*(?P<title>[^\r\n]*))?[ \t]*$"
)
# "Anexă", "ANEXA nr. 2": an annex is its own chunk, named "Anexa" or "Anexa 2".
_ANNEX_HEADING = re.compile(
    r"(?m)^[ \t]*(?:ANEX[AĂ]|Anex[aă])(?:[ \t]+nr\.[ \t]*(?P<number>\d+))?[ \t]*$"
)
# The signatures after the last article are not law text: they end that article,
# and nothing is kept until the next annex.
_SIGNATURES = re.compile(r"(?m)^[ \t]*PRIM-MINISTRU[ \t]*$")


@dataclass(frozen=True)
class LawArticle:
    law_name: str
    article_number: str
    text: str
    source_url: str


def article_label(article_number: str) -> str:
    """ "9" -> "Art. 9", "Anexa" -> "Anexa"."""
    return f"Art. {article_number}" if article_number[:1].isdigit() else article_number


def normalize_article_number(number: str) -> str:
    """The Civil Code writes "1.707" for article 1707; store and look it up as "1707"."""
    return re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", number)


@dataclass(frozen=True)
class _Boundary:
    start: int
    end: int
    number: str | None  # None: signatures, which start no chunk
    title: str | None = None


def _boundaries(text: str, article_numbers: set[str] | None) -> list[_Boundary]:
    boundaries = [
        _Boundary(
            match.start(),
            match.end(),
            normalize_article_number(match.group("number")),
            match.group("title"),
        )
        for match in _ARTICLE_HEADING.finditer(text)
        if article_numbers is None
        or normalize_article_number(match.group("number")) in article_numbers
    ]
    for match in _ANNEX_HEADING.finditer(text):
        number = f"Anexa {match.group('number')}" if match.group("number") else "Anexa"
        boundaries.append(_Boundary(match.start(), match.end(), number))
    boundaries.extend(_Boundary(m.start(), m.end(), None) for m in _SIGNATURES.finditer(text))
    return sorted(boundaries, key=lambda boundary: boundary.start)


def split_articles(
    text: str,
    law_name: str,
    source_url: str,
    article_numbers: set[str] | None = None,
) -> list[LawArticle]:
    """Split a consolidated law into article and annex records.

    ``article_numbers`` can be used when the source includes quoted articles
    from other laws inside an amendment article.
    """
    normalized_text = normalize_diacritics(text)
    boundaries = _boundaries(normalized_text, article_numbers)

    articles: list[LawArticle] = []
    for index, boundary in enumerate(boundaries):
        if boundary.number is None:
            continue
        end = boundaries[index + 1].start if index + 1 < len(boundaries) else len(normalized_text)
        body = normalized_text[boundary.end : end].strip()
        if boundary.title:
            body = f"{boundary.title}\n{body}" if body else boundary.title
        if not body:
            raise ValueError(f"Article {boundary.number} has no text")
        articles.append(
            LawArticle(
                law_name=law_name,
                article_number=boundary.number,
                text=body,
                source_url=source_url,
            )
        )
    return articles
