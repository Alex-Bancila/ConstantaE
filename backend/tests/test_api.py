from app.schemas import AnalysisResponse


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_analyze_returns_all_three_results(client, example_page):
    response = client.post("/analyze", json=example_page)

    assert response.status_code == 200
    result = AnalysisResponse.model_validate(response.json())
    assert result.status == "done"
    assert len(result.images) == len(example_page["images"])
    assert result.trust is not None
    assert result.legal is not None


def test_response_uses_camel_case(client, example_page):
    body = client.post("/analyze", json=example_page).json()

    assert "analysisId" in body
    assert "aiProbability" in body["images"][0]


def test_mock_mode_returns_fixed_photo_summary(client, example_page):
    """Mock mode returns a fixed summary in the request language (issue 102)."""
    from app.ai.vision.summary import MOCK_PHOTO_SUMMARY

    body = client.post("/analyze", json={**example_page, "language": "ro"}).json()
    assert body["photoSummary"] == MOCK_PHOTO_SUMMARY["ro"]

    body_en = client.post("/analyze", json={**example_page, "language": "en"}).json()
    assert body_en["photoSummary"] == MOCK_PHOTO_SUMMARY["en"]


def test_photo_summary_is_null_when_no_images(client, example_page):
    body = client.post("/analyze", json={**example_page, "images": []}).json()
    assert body["photoSummary"] is None


def test_language_defaults_to_romanian_when_omitted(client, example_page):
    from app.ai.vision.summary import MOCK_PHOTO_SUMMARY

    page = {k: v for k, v in example_page.items() if k != "language"}
    body = client.post("/analyze", json=page).json()
    assert body["photoSummary"] == MOCK_PHOTO_SUMMARY["ro"]


def test_get_analysis_returns_saved_result(client, example_page):
    created = client.post("/analyze", json=example_page).json()

    fetched = client.get(f"/analyze/{created['analysisId']}")

    assert fetched.status_code == 200
    assert fetched.json() == created


def test_get_unknown_analysis_is_404(client):
    assert client.get("/analyze/does-not-exist").status_code == 404
