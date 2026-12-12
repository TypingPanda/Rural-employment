from unittest.mock import MagicMock

import pytest

from app.routes import jobs
from app.services.fraud_service import UPFRONT_FEE_REASON, rule_score, tier

def test_upfront_fee_is_flagged():
    score, reasons = rule_score("Pay 3000 registration fee before joining. Earn Rs 80000", 80000, 0)
    assert tier(score) == "high"
    assert any("upfront" in r.lower() for r in reasons)

def test_normal_listing_is_low_risk():
    score, _ = rule_score("House wiring and panel work in Hosur.", 16500, 2)
    assert tier(score) == "low"


@pytest.mark.parametrize("description", [
    "No registration fee is required.",
    "The registration fee is not required.",
    "Apply without a joining fee.",
])
def test_no_fee_statement_is_not_flagged(description):
    _, reasons = rule_score(description, 16500, 2)
    assert UPFRONT_FEE_REASON not in reasons


def test_no_fee_statement_does_not_hide_separate_payment_request():
    _, reasons = rule_score(
        "No registration fee is required, but pay 3000 before joining.", 16500, 2
    )
    assert UPFRONT_FEE_REASON in reasons


@pytest.mark.parametrize("ai_available", [True, False])
def test_upfront_fee_job_is_held_even_if_combined_score_is_low(monkeypatch, ai_available):
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.mappings.return_value.first.return_value = {
        "employer_id": 1, "trust_score": 100, "verification_status": "iti_vouched"
    }
    transaction = engine.begin.return_value.__enter__.return_value
    transaction.execute.return_value.scalar_one.return_value = 10
    monkeypatch.setattr(jobs, "engine", engine)
    monkeypatch.setattr(jobs, "embed", lambda value: [0.0])
    monkeypatch.setattr(jobs.audit_service, "log", MagicMock())
    monkeypatch.setattr(jobs.fraud_service, "ai_score", lambda **kwargs: {
        "available": ai_available,
        "score": 0 if ai_available else None,
        "reasons": [],
    })

    result = jobs.submit_job(jobs.JobIn(
        employer_id=1,
        title="Wiring technician",
        description="Pay 3000 registration fee before joining.",
        district="Hosur",
        salary=16500,
        experience_required=2,
    ))

    assert result["status"] == "held"
    assert result["risk_level"] == "high"
    assert result["risk_score"] >= 61
    assert UPFRONT_FEE_REASON in result["reasons"]
    assert transaction.execute.call_args_list[0].args[1]["st"] == "held"
    assert transaction.execute.call_args_list[1].args[1]["level"] == "high"
