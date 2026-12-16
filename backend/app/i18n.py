"""Texts the backend sends to the user, in Romanian and English (issue #81).

The extension sends `language` ("ro" or "en") with the page; Romanian is the default.
There are three kinds of text:

- Messages the backend writes for one request (trust checks and notices): written
  directly in the request language with `text(key, language, ...)`.
- Image signals: the detector writes them in canonical English, and that is what the
  image cache keeps, so a cached result is the same for every language. `signal()`
  translates one just before the response is built.
- API error details (`{"detail": "..."}`): the endpoints raise them in canonical
  English and the exception handlers in app/main.py translate them with
  `error_detail()`, using the request's `Accept-Language` header.

English is the canonical language, so a text with no Romanian entry is sent as it is.
Romanian uses the comma-below letters ș and ț, never the cedilla forms ş and ţ.
"""

import re
from collections.abc import Callable

from app.schemas import Language

DEFAULT_LANGUAGE: Language = "ro"
LANGUAGES: tuple[Language, ...] = ("ro", "en")

MESSAGES: dict[str, dict[Language, str]] = {
    # Trust checks (app/services/trust.py)
    "trust.https.passed": {
        "ro": "Site-ul folosește HTTPS.",
        "en": "The site uses HTTPS.",
    },
    "trust.https.failed": {
        "ro": "Site-ul nu folosește HTTPS.",
        "en": "The site does not use HTTPS.",
    },
    "trust.cui.missing": {
        "ro": "Pe pagină nu am găsit codul de înregistrare al firmei (CUI).",
        "en": "No company registration number (CUI) was found on the page.",
    },
    "trust.cui.bad_format": {
        "ro": "Codul de înregistrare al firmei (CUI) „{cui}” nu are un format valid.",
        "en": 'The company registration number (CUI) "{cui}" is not in a valid format.',
    },
    "trust.cui.bad_check_digit": {
        "ro": (
            "Codul de înregistrare al firmei (CUI) „{cui}” nu este valid: "
            "cifra de control nu se potrivește."
        ),
        "en": (
            'The company registration number (CUI) "{cui}" is invalid: '
            "its check digit does not match."
        ),
    },
    "trust.cui.valid": {
        "ro": "Cod de înregistrare al firmei (CUI) valid: {cui}.",
        "en": "Valid company registration number (CUI): {cui}.",
    },
    "trust.anaf.not_found": {
        "ro": "ANAF nu are nicio firmă înregistrată cu CUI {cui}.",
        "en": "ANAF has no company registered with CUI {cui}.",
    },
    "trust.anaf.inactive": {
        "ro": "ANAF arată firma {name} (CUI {cui}) ca inactivă.",
        "en": "ANAF lists {name} (CUI {cui}) as inactive.",
    },
    "trust.anaf.active": {
        "ro": "ANAF confirmă firma: {name} (CUI {cui}).",
        "en": "ANAF confirms the company: {name} (CUI {cui}).",
    },
    "trust.price.suspicious": {
        "ro": (
            "Prețul ({price}) este cu {percent}% sub prețul obișnuit, de aproximativ "
            "{typical}, pentru {product}. Ofertele atât de ieftine sunt adesea înșelătorii."
        ),
        "en": (
            "The price ({price}) is {percent}% below the typical price of about {typical} "
            "for {product}. Offers this cheap are often scams."
        ),
    },
    "trust.price.normal": {
        "ro": "Prețul este obișnuit pentru {product} (de obicei aproximativ {typical}).",
        "en": "The price is in a normal range for {product} (typically about {typical}).",
    },
    "trust.anpc.present": {
        "ro": "Linkul către ANPC, cerut de lege, este prezent.",
        "en": "The ANPC link required by law is present.",
    },
    "trust.anpc.missing": {
        "ro": "Lipsește linkul către ANPC, cerut de lege.",
        "en": "The ANPC link required by law is missing.",
    },
    "trust.sol.present": {
        "ro": (
            "Linkul SAL/SOL (soluționarea litigiilor prin ANPC sau platforma online a UE) "
            "este prezent."
        ),
        "en": "The SAL/SOL (ANPC or EU online dispute resolution) link is present.",
    },
    "trust.sol.missing": {
        "ro": (
            "Lipsește linkul SAL/SOL (soluționarea litigiilor prin ANPC sau platforma online a UE)."
        ),
        "en": "The SAL/SOL (ANPC or EU online dispute resolution) link is missing.",
    },
    "trust.return_policy.found": {
        "ro": "Am găsit o politică de retur.",
        "en": "A return policy was found.",
    },
    "trust.return_policy.missing": {
        "ro": "Nu am găsit nicio politică de retur.",
        "en": "No return policy was found.",
    },
    "trust.notice.private_seller": {
        "ro": (
            "Legislația privind protecția consumatorilor nu se aplică vânzărilor "
            "între persoane fizice."
        ),
        "en": "Consumer protection law does not apply to sales between private individuals.",
    },
}


def text(key: str, language: Language, **values: object) -> str:
    """The message `key` in `language`, with `{name}` placeholders filled from `values`."""
    return MESSAGES[key][language].format(**values)


# --- Image signals ---------------------------------------------------------------
# Each pattern matches one canonical (English) signal written by app/ai/vision/detector.py
# or app/services/analysis.py. In Romanian, failure signals drop the technical detail after
# the colon, which is an English exception message.


def _decimal(value: str) -> str:
    return value.replace(".", ",")


_SIGNALS_RO: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = [
    (re.compile(r"\[MOCK\] fake score"), lambda m: "[MOCK] scor fictiv"),
    (re.compile(r"No camera EXIF data"), lambda m: "Fără date EXIF de la o cameră foto"),
    (
        re.compile(r"Camera EXIF data present \((?P<camera>.*)\)"),
        lambda m: f"Date EXIF de la o cameră foto ({m['camera']})",
    ),
    (
        re.compile(r"EXIF Software names AI tool \((?P<tool>.*)\)"),
        lambda m: f"Câmpul EXIF Software numește un program AI ({m['tool']})",
    ),
    (
        re.compile(r"C2PA content credentials indicate AI generation"),
        lambda m: "Credențialele de conținut C2PA indică o imagine generată de AI",
    ),
    (
        re.compile(r"C2PA content credentials present"),
        lambda m: "Imaginea are credențiale de conținut C2PA",
    ),
    (
        re.compile(r"Model score (?P<score>[0-9.]+)(?: \((?P<model>.*)\))?"),
        lambda m: (
            f"Scorul modelului: {_decimal(m['score'])}" + (f" ({m['model']})" if m["model"] else "")
        ),
    ),
    (
        re.compile(r"Image download failed(?::.*)?", re.DOTALL),
        lambda m: "Imaginea nu a putut fi descărcată",
    ),
    (
        re.compile(r"Invalid image data(?::.*)?", re.DOTALL),
        lambda m: "Fișierul nu este o imagine validă",
    ),
    (
        re.compile(r"Image analysis failed(?::.*)?", re.DOTALL),
        lambda m: "Analiza imaginii a eșuat",
    ),
]


def signal(value: str, language: Language) -> str:
    """Translate one canonical image signal. Unknown signals are returned unchanged."""
    if language == "en":
        return value
    for pattern, render in _SIGNALS_RO:
        match = pattern.fullmatch(value)
        if match:
            return render(match)
    return value


# --- API error details -------------------------------------------------------------
# Keyed by the canonical English detail the endpoints raise (app/api/*.py and
# app/services/rate_limit.py). tests/test_i18n.py checks that each one has an entry.
# A 422 from request validation keeps FastAPI's list of errors, whose `msg` texts stay
# in English: the `type` and `loc` fields are what a client should read.

_ERRORS_RO: dict[str, str] = {
    "Analysis not found": "Analiza nu a fost găsită",
    "Analysis is not finished": "Analiza nu s-a terminat",
    "Saved analysis not found": "Analiza salvată nu a fost găsită",
    "Invalid cursor": "Cursor nevalid",
    "Invalid email or password": "Emailul sau parola sunt incorecte",
    "Email already registered": "Există deja un cont cu acest email",
    "Not authenticated": "Nu ești autentificat",
    "Accounts are not available": "Conturile nu sunt disponibile",
    "Too many requests. Please try again later.": (
        "Prea multe cereri. Încearcă din nou mai târziu."
    ),
    # Starlette's own details, for an unknown path or method.
    "Not Found": "Adresa nu a fost găsită",
    "Method Not Allowed": "Metoda nu este permisă",
}


def error_detail(detail: object, language: Language) -> object:
    """Translate an error detail string. Anything else (e.g. a 422 error list) is unchanged."""
    if language == "ro" and isinstance(detail, str):
        return _ERRORS_RO.get(detail, detail)
    return detail


def language_from_header(accept_language: str | None) -> Language:
    """The first supported language in an Accept-Language header, by weight; else Romanian.

    "en-GB,en;q=0.9" gives "en"; "fr-FR,ro;q=0.5" gives "ro"; no header gives "ro".
    """
    if not accept_language:
        return DEFAULT_LANGUAGE
    ranked: list[tuple[float, int, str]] = []
    for position, part in enumerate(accept_language.split(",")):
        tag, _, params = part.strip().partition(";")
        weight = 1.0
        for param in params.split(";"):
            name, _, value = param.strip().partition("=")
            if name.strip().lower() == "q":
                try:
                    weight = float(value)
                except ValueError:
                    weight = 0.0
        ranked.append((-weight, position, tag.strip().split("-")[0].lower()))
    for negative_weight, _, primary in sorted(ranked):
        if negative_weight < 0:  # q=0 means "not acceptable"
            for language in LANGUAGES:
                if language == primary:
                    return language
    return DEFAULT_LANGUAGE
