"""Loads the shared mock data used when AI_MODE=mock."""

from functools import lru_cache

from pydantic import BaseModel

from app.config import MOCK_ANALYSIS_FILE
from app.schemas import AnalysisResponse, Language


@lru_cache
def mock_analysis() -> AnalysisResponse:
    return AnalysisResponse.model_validate_json(MOCK_ANALYSIS_FILE.read_text(encoding="utf-8"))


# Romanian for the fixed English texts of the mock legal report in shared/mock-analysis.json
# (issue #81). It also covers the texts the structured report of #137/#138 adds. A text
# with no entry is returned as it is; quotes from a shop's terms are left as written.
MOCK_TEXTS_RO: dict[str, str] = {
    "[MOCK] When you buy online you can withdraw from the contract within 14 days without "
    "giving a reason. The seller must clearly display its identity and contact details. "
    "This text is placeholder data, not real legal analysis.": (
        "[MOCK] Când cumperi online, te poți retrage din contract în 14 zile, fără să dai "
        "un motiv. Vânzătorul trebuie să își afișeze clar identitatea și datele de contact. "
        "Acest text este un exemplu, nu o analiză juridică reală."
    ),
    "[MOCK] Right of withdrawal: 14 days to withdraw from a distance contract.": (
        "[MOCK] Dreptul de retragere: 14 zile pentru a te retrage dintr-un contract la distanță."
    ),
    "[MOCK] Information the trader must provide before a distance contract is concluded.": (
        "[MOCK] Informațiile pe care comerciantul trebuie să le dea înainte de încheierea "
        "unui contract la distanță."
    ),
    "[MOCK] You can withdraw from the contract within 14 days without giving a reason.": (
        "[MOCK] Te poți retrage din contract în 14 zile, fără să dai un motiv."
    ),
    "[MOCK] The seller must clearly display its identity and contact details.": (
        "[MOCK] Vânzătorul trebuie să își afișeze clar identitatea și datele de contact."
    ),
    "[MOCK] The law gives you 14 days to withdraw from an online purchase.": (
        "[MOCK] Legea îți dă 14 zile să te retragi dintr-o cumpărare online."
    ),
}


def localize[M: BaseModel](model: M, language: Language) -> M:
    """A copy of a mock model with its known fixed texts in `language`."""
    if language == "en":
        return model
    return type(model).model_validate(_translate(model.model_dump()))


def _translate(value: object) -> object:
    if isinstance(value, str):
        return MOCK_TEXTS_RO.get(value, value)
    if isinstance(value, dict):
        return {key: _translate(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_translate(item) for item in value]
    return value
