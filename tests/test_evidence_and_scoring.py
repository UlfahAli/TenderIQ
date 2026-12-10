from tests.conftest import synthetic_conclusion
import pytest

from tests.fixtures.documents import CERTIFICATE, EXPERIENCE

SCORE_INPUTS = (
    ("experience", 30, 100),
    ("delivery_capacity", 25, 92),
    ("financial_suitability", 20, 90),
    ("strategic_alignment", 15, 80),
    ("commercial_attractiveness", 10, 80),
)


@pytest.fixture
def scored_assessment(assessment, request_api):
    request_api("PUT", "/profile", "customer", json={
        "capabilities": "Synthetic hosting and support",
        "experience": "Two fictional council service projects",
        "certifications": "Cyber Essentials Plus is not held",
        "delivery_capacity": "Synthetic support team",
        "financial_suitability": "Synthetic capacity information",
        "commercial_objectives": "Test public sector procurement assessment",
    })
    assessment["scores"] = [
        {"category": category, "weight": weight, "score": score,
         "rationale": "Synthetic scoring input", "finding_indices": [0]}
        for category, weight, score in SCORE_INPUTS
    ]
    return assessment


def test_source_excerpt_matches_with_normalised_whitespace(request_api, analysis_case, assessment):
    case, document = analysis_case
    assessment["findings"][0]["citation"]["excerpt"] = EXPERIENCE.replace("provide two", "provide\n  two")
    saved = request_api("POST", case + "/assessments", "analyst", status=201, json=assessment).json()
    finding = saved["findings"][0]
    assert finding["verification"] == "excerpt_matched"
    assert finding["citation"]["document_id"] == document["id"]
    assert finding["citation"]["document_version"] == 1
    assert finding["citation"]["location"] == "page:1"


def test_source_excerpt_must_exist_at_selected_location(request_api, analysis_case, assessment):
    case, _ = analysis_case
    assessment["findings"][0]["citation"]["excerpt"] = "Suppliers must provide ten examples."
    error = request_api("POST", case + "/assessments", "analyst", status=422, json=assessment).json()
    assert error["detail"] == "Citation excerpt does not match the selected source location"


def test_weighted_score_with_complete_inputs(request_api, analysis_case, scored_assessment):
    case, _ = analysis_case
    saved = request_api("POST", case + "/assessments", "analyst", status=201,
                        json=scored_assessment).json()
    assert saved["strategic_score"] == 91
    assert saved["eligibility"] == "insufficient_evidence"


@pytest.mark.parametrize("bad_weight", [-1, 31, 101])
def test_invalid_weights_are_rejected(request_api, analysis_case, scored_assessment, bad_weight):
    case, _ = analysis_case
    scored_assessment["scores"][0]["weight"] = bad_weight
    request_api("POST", case + "/assessments", "analyst", status=422, json=scored_assessment)


def test_incomplete_inputs_do_not_produce_a_score(request_api, analysis_case, scored_assessment):
    case, _ = analysis_case
    scored_assessment["scores"][0]["score"] = None
    saved = request_api("POST", case + "/assessments", "analyst", status=201,
                        json=scored_assessment).json()
    assert saved["strategic_score"] is None


def test_mandatory_failure_remains_not_met_with_high_score(request_api, analysis_case, scored_assessment):
    case, document = analysis_case
    scored_assessment["findings"].append({
        "kind": "requirement", "classification": "fact", "statement": CERTIFICATE,
        "explanation": "The fictional supplier lacks the required certificate.",
        "mandatory": True, "eligibility": "verified_failed",
        "eligibility_rationale": "The confirmed synthetic profile states that the certificate is not held.",
        "citation": {"document_id": document["id"], "location": "page:1", "excerpt": CERTIFICATE},
    })
    scored_assessment["conclusion"] = synthetic_conclusion("bid", (0, 1))
    rejected = request_api("POST", case + "/assessments", "analyst", status=422, json=scored_assessment).json()
    assert "mandatory eligibility failure" in rejected["detail"]
    scored_assessment["conclusion"] = synthetic_conclusion("dont_bid", (1,))
    saved = request_api("POST", case + "/assessments", "analyst", status=201,
                        json=scored_assessment).json()
    assert saved["strategic_score"] == 91
    assert saved["eligibility"] == "not_met"
    assert saved["conclusion"]["decision"] == "dont_bid"
