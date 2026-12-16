"""Texts in the user's language (issue #81)."""

import ast
import re
import string

import pytest

from app import i18n
from app.ai.vision.detector import DOWNLOAD_FAILED_SIGNAL, INVALID_IMAGE_SIGNAL, MODEL_ID
from app.config import REPO_ROOT, get_settings
from app.mock import MOCK_TEXTS_RO
from app.schemas import ImageResult, LegalReport, PageData
from app.services import analysis
from app.services.analysis import IMAGE_FAILED_SIGNAL
from app.services.rate_limit import RateLimitExceeded
from app.services.trust import run_trust_checks
from app.workers import cache

CEDILLA = re.compile("[şţŞŢ]")

# Every signal the detector and the analysis write, in canonical English.
CANONICAL_SIGNALS = [
    "[MOCK] fake score",
    "No camera EXIF data",
    "Camera EXIF data present (Canon EOS 250D)",
    "EXIF Software names AI tool (Midjourney v6.1)",
    "C2PA content credentials indicate AI generation",
    "C2PA content credentials present",
    f"Model score 0.87 ({MODEL_ID})",
    "Model score 0.87",
    DOWNLOAD_FAILED_SIGNAL,
    f"{INVALID_IMAGE_SIGNAL}: cannot identify image file <_io.BytesIO object>",
    f"{IMAGE_FAILED_SIGNAL}: RuntimeError",
]

# English words that must not show up in a Romanian response.
ENGLISH = re.compile(
    r"\b(the|is|was|found|missing|present|link|price|uses|score|image|camera|data|"
    r"failed|invalid|withdraw|seller|placeholder)\b",
    re.IGNORECASE,
)


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.mark.parametrize("key", sorted(i18n.MESSAGES))
def test_every_message_has_both_languages_with_the_same_placeholders(key):
    texts = i18n.MESSAGES[key]
    assert set(texts) == {"ro", "en"}
    assert _placeholders(texts["ro"]) == _placeholders(texts["en"])


def test_romanian_texts_use_comma_below_letters_not_cedillas():
    romanian = [
        *(texts["ro"] for texts in i18n.MESSAGES.values()),
        *(i18n.signal(value, "ro") for value in CANONICAL_SIGNALS),
        *(i18n.error_detail(value, "ro") for value in i18n._ERRORS_RO),
        *MOCK_TEXTS_RO.values(),
    ]
    assert [text for text in romanian if CEDILLA.search(text)] == []


@pytest.mark.parametrize("value", CANONICAL_SIGNALS)
def test_every_canonical_signal_has_a_romanian_text(value):
    romanian = i18n.signal(value, "ro")
    assert romanian != value
    # Data in brackets (camera, AI tool, model name) is kept as it is.
    words = re.sub(r"\(.*\)", "", romanian.removeprefix("[MOCK]"))
    assert ENGLISH.search(words) is None, romanian
    assert i18n.signal(value, "en") == value


def test_signals_keep_their_data_and_drop_english_error_details():
    assert i18n.signal("Camera EXIF data present (Canon EOS 250D)", "ro") == (
        "Date EXIF de la o cameră foto (Canon EOS 250D)"
    )
    assert i18n.signal(f"Model score 0.87 ({MODEL_ID})", "ro") == (
        f"Scorul modelului: 0,87 ({MODEL_ID})"
    )
    assert i18n.signal(f"{IMAGE_FAILED_SIGNAL}: RuntimeError", "ro") == "Analiza imaginii a eșuat"


def test_unknown_signal_is_sent_unchanged():
    assert i18n.signal("Something new", "ro") == "Something new"


def _raised_details() -> set[str]:
    """Every string detail an endpoint raises, found in the source of app/api."""
    details: set[str] = set()
    for path in (REPO_ROOT / "backend" / "app" / "api").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = {
            target.id: node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
            for target in node.targets
            if isinstance(target, ast.Name) and isinstance(node.value.value, str)
        }
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "HTTPException"):
                continue
            args = [kw.value for kw in node.keywords if kw.arg == "detail"] or node.args[1:2]
            for arg in args:
                if isinstance(arg, ast.Constant):
                    details.add(arg.value)
                elif isinstance(arg, ast.Name):
                    details.add(constants[arg.id])
    return details


def test_every_api_error_detail_has_a_romanian_text():
    details = _raised_details() | {RateLimitExceeded(1).detail}
    assert len(details) >= 8
    assert sorted(details - set(i18n._ERRORS_RO)) == []


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "ro"),
        ("", "ro"),
        ("en", "en"),
        ("en-GB,en;q=0.9", "en"),
        ("ro-RO,ro;q=0.9,en;q=0.8", "ro"),
        ("fr-FR,fr;q=0.9,en;q=0.5", "en"),
        ("fr-FR,de;q=0.9", "ro"),
        ("ro;q=0.2,en;q=0.8", "en"),
        ("en;q=0,ro;q=0.1", "ro"),
        ("*", "ro"),
        ("en;q=abc", "ro"),
    ],
)
def test_language_from_accept_language_header(header, expected):
    assert i18n.language_from_header(header) == expected


# --- Trust checks ------------------------------------------------------------------


def _page(language: str | None, **extra) -> PageData:
    data = {"url": "http://shop.example", "seller": {"cui": "RO123"}, **extra}
    if language is not None:
        data["language"] = language
    return PageData.model_validate(data)


def test_trust_messages_are_in_romanian_by_default():
    report = run_trust_checks(_page(None))
    messages = {check.id: check.message for check in report.checks}
    assert messages["https"] == "Site-ul nu folosește HTTPS."
    assert messages["anpc_link"] == "Lipsește linkul către ANPC, cerut de lege."
    assert messages["return_policy"] == "Nu am găsit nicio politică de retur."
    assert "„RO123”" in messages["cui_valid"]


def test_trust_messages_follow_the_request_language():
    ro = run_trust_checks(_page("ro"))
    en = run_trust_checks(_page("en"))
    assert [check.id for check in ro.checks] == [check.id for check in en.checks]
    assert {check.id: check.message for check in en.checks}["https"] == (
        "The site does not use HTTPS."
    )
    for check in ro.checks:
        assert ENGLISH.search(check.message) is None, check.message


@pytest.mark.parametrize("language", ["ro", "en"])
def test_suspicious_price_message_in_both_languages(language):
    page = _page(language, title="iPhone 16 Pro Max 256GB", price=850, currency="RON")
    check = next(c for c in run_trust_checks(page).checks if c.id == "suspicious_price")
    assert "87%" in check.message
    assert "6 500 RON" in check.message
    assert ("Prețul" in check.message) == (language == "ro")


# --- POST /analyze -------------------------------------------------------------------


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def _user_texts(body: dict) -> list[str]:
    """The texts the popup shows: not urls, ids, law names or the quoted articles."""
    texts = [signal for image in body["images"] for signal in image["signals"]]
    texts += [check["message"] for check in body["trust"]["checks"]]
    texts += body["trust"]["notices"]
    texts.append(body["photoSummary"])
    texts.append(body["legal"]["summary"])
    return texts


def test_analyze_in_romanian_has_no_english_text(client, example_page):
    body = client.post("/analyze", json={**example_page, "language": "ro"}).json()

    assert body["images"][0]["signals"] == ["[MOCK] scor fictiv"]
    assert body["legal"]["summary"].startswith("[MOCK] Când cumperi online")
    for text in _user_texts(body):
        assert ENGLISH.search(text.removeprefix("[MOCK]")) is None, text


def test_analyze_in_english(client, example_page):
    body = client.post("/analyze", json={**example_page, "language": "en"}).json()

    assert body["images"][0]["signals"] == ["[MOCK] fake score"]
    assert body["legal"]["summary"].startswith("[MOCK] When you buy online")
    messages = {check["id"]: check["message"] for check in body["trust"]["checks"]}
    assert messages["https"] == "The site uses HTTPS."


def test_analyze_without_language_answers_in_romanian(client, example_page):
    page = {key: value for key, value in example_page.items() if key != "language"}

    body = client.post("/analyze", json=page).json()

    assert body == {
        **client.post("/analyze", json={**page, "language": "ro"}).json(),
        "analysisId": body["analysisId"],
    }
    assert body["images"][0]["signals"] == ["[MOCK] scor fictiv"]


@pytest.mark.parametrize("language", ["fr", "RO", "en-US", None, 1])
def test_unknown_language_is_rejected_with_422(client, example_page, language):
    response = client.post("/analyze", json={**example_page, "language": language})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "language"]


def test_a_stored_analysis_keeps_the_language_it_was_made_in(client, example_page):
    created = client.post("/analyze", json={**example_page, "language": "en"}).json()

    fetched = client.get(
        f"/analyze/{created['analysisId']}", headers={"Accept-Language": "ro"}
    ).json()

    assert fetched == created


def test_cached_image_results_stay_canonical_and_serve_both_languages(client, example_page):
    url = example_page["images"][0]

    english = client.post("/analyze", json={**example_page, "language": "en"}).json()
    assert cache.get(url).signals == ["[MOCK] fake score"]
    romanian = client.post("/analyze", json={**example_page, "language": "ro"}).json()
    english_again = client.post("/analyze", json={**example_page, "language": "en"}).json()

    assert english["images"][0]["signals"] == ["[MOCK] fake score"]
    assert romanian["images"][0]["signals"] == ["[MOCK] scor fictiv"]
    assert english_again["images"][0]["signals"] == ["[MOCK] fake score"]
    assert cache.get(url).signals == ["[MOCK] fake score"]


def test_photo_summary_reads_the_canonical_signals_before_translation(
    client, monkeypatch, example_page
):
    """In real mode the summary spots AI proof in the English signals, then they are translated."""
    monkeypatch.setenv("AI_MODE", "real")
    get_settings.cache_clear()
    signals = ["EXIF Software names AI tool (Midjourney)", "No camera EXIF data"]
    monkeypatch.setattr(
        "app.ai.vision.detect",
        lambda url: ImageResult(url=url, ai_probability=0.2, signals=signals),
    )
    monkeypatch.setattr(
        analysis, "generate_report", lambda page, checks: LegalReport(summary="-", citations=[])
    )

    page = {**example_page, "images": example_page["images"][:1], "language": "ro"}
    body = client.post("/analyze", json=page).json()

    assert body["photoSummary"] == "Metadatele fotografiei o marchează drept generată de AI."
    assert body["images"][0]["signals"] == [
        "Câmpul EXIF Software numește un program AI (Midjourney)",
        "Fără date EXIF de la o cameră foto",
    ]


def test_legal_report_gets_the_page_language(client, monkeypatch, example_page):
    received = []

    def report(page, failed_checks):
        received.append((page.language, [check.message for check in failed_checks]))
        return LegalReport(summary="-", citations=[])

    monkeypatch.setattr(analysis, "generate_report", report)

    client.post("/analyze", json={**example_page, "language": "en"})
    client.post("/analyze", json={**example_page, "language": "ro"})

    (en_language, en_problems), (ro_language, ro_problems) = received
    assert (en_language, ro_language) == ("en", "ro")
    assert "The ANPC link required by law is missing." in en_problems
    assert "Lipsește linkul către ANPC, cerut de lege." in ro_problems


# --- Error details -----------------------------------------------------------------


def test_error_detail_is_romanian_without_accept_language(client):
    response = client.get("/analyze/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {"detail": "Analiza nu a fost găsită"}


def test_error_detail_follows_accept_language(client):
    english = client.get("/analyze/does-not-exist", headers={"Accept-Language": "en-GB,en"})
    romanian = client.get("/analyze/does-not-exist", headers={"Accept-Language": "ro"})

    assert english.json() == {"detail": "Analysis not found"}
    assert romanian.json() == {"detail": "Analiza nu a fost găsită"}


def test_unknown_path_detail_is_translated_too(client):
    assert client.get("/no-such-path").json() == {"detail": "Adresa nu a fost găsită"}


def test_http_error_headers_are_kept(client):
    response = client.get("/me", headers={"Authorization": "Bearer nope"})

    # 503 without a database, 401 with one: either way the detail is translated.
    assert response.json()["detail"] in {"Conturile nu sunt disponibile", "Nu ești autentificat"}
    if response.status_code == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_rate_limit_detail_follows_accept_language(client, monkeypatch, example_page):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    get_settings.cache_clear()
    assert client.post("/analyze", json=example_page).status_code == 200

    romanian = client.post("/analyze", json=example_page)
    english = client.post("/analyze", json=example_page, headers={"Accept-Language": "en"})

    assert romanian.status_code == english.status_code == 429
    assert romanian.json() == {"detail": "Prea multe cereri. Încearcă din nou mai târziu."}
    assert english.json() == {"detail": "Too many requests. Please try again later."}
    assert "Retry-After" in romanian.headers
