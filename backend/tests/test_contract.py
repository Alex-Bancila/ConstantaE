"""The shared example files must always match the schemas."""

import json

from app.config import MOCK_ANALYSIS_FILE, REPO_ROOT
from app.schemas import (
    AnalysisResponse,
    AuthResponse,
    PageData,
    SavedAnalysis,
    SavedAnalysisList,
    User,
)


def test_mock_analysis_matches_schema():
    AnalysisResponse.model_validate_json(MOCK_ANALYSIS_FILE.read_text(encoding="utf-8"))


def test_example_page_matches_schema():
    data = json.loads((REPO_ROOT / "shared" / "example-page.json").read_text(encoding="utf-8"))
    PageData.model_validate(data)


def test_example_auth_response_matches_schema():
    data = (REPO_ROOT / "shared" / "example-auth-response.json").read_text(encoding="utf-8")
    AuthResponse.model_validate_json(data)


def test_example_user_matches_schema():
    User.model_validate_json(
        (REPO_ROOT / "shared" / "example-user.json").read_text(encoding="utf-8")
    )


def test_example_saved_analysis_list_matches_schema():
    data = (REPO_ROOT / "shared" / "example-saved-analysis-list.json").read_text(encoding="utf-8")
    SavedAnalysisList.model_validate_json(data)


def test_example_saved_analysis_matches_schema():
    data = (REPO_ROOT / "shared" / "example-saved-analysis.json").read_text(encoding="utf-8")
    SavedAnalysis.model_validate_json(data)
