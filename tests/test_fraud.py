from app.services.fraud_service import rule_score, tier

def test_upfront_fee_is_flagged():
    score, reasons = rule_score("Pay 3000 registration fee before joining. Earn Rs 80000", 80000, 0)
    assert tier(score) == "high"
    assert any("upfront" in r.lower() for r in reasons)

def test_normal_listing_is_low_risk():
    score, _ = rule_score("House wiring and panel work in Hosur.", 16500, 2)
    assert tier(score) == "low"
