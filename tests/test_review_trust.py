from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.routes import jobs


class ReviewStore:
    def __init__(self, trust):
        self.trust = trust
        self.status = "held"
        self.review_status = "pending"
        self.events = []

    def execute(self, query, params):
        sql = str(query)
        if "SELECT j.status" in sql:
            row = {"status": self.status, "employer_id": 1, "trust_score": self.trust}
        elif "SELECT new_value" in sql:
            row = {"new_value": self.events[-1]["new"]} if self.events else None
        elif "UPDATE jobs" in sql:
            self.status = params["s"]
            return None
        elif "UPDATE employers" in sql:
            self.trust = params["score"]
            return None
        elif "UPDATE fraud_records" in sql:
            self.review_status = params["r"]
            return None
        else:
            raise AssertionError(f"Unexpected query: {sql}")
        return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: row))


@pytest.fixture
def review_store(monkeypatch):
    store = ReviewStore(50)
    monkeypatch.setattr(jobs, "engine", SimpleNamespace(begin=lambda: nullcontext(store)))

    def log(conn, actor, action, entity, entity_id, old, new):
        store.events.append({
            "actor": actor, "action": action, "entity": entity,
            "entity_id": entity_id, "old": old, "new": new,
        })

    monkeypatch.setattr(jobs.audit_service, "log", log)
    return store


@pytest.mark.parametrize(("initial", "decision", "expected"), [
    (50, "approved", 55),
    (50, "rejected", 35),
    (50, "hold", 50),
    (98, "approved", 100),
    (5, "rejected", 0),
])
def test_review_changes_trust_and_records_audit(review_store, initial, decision, expected):
    review_store.trust = initial
    result = jobs.review_job(7, jobs.Decision(decision=decision, reviewer="reviewer-1"))

    assert review_store.trust == expected
    assert result["job_id"] == 7
    event = review_store.events[-1]
    assert event["entity_id"] == 7
    assert event["actor"] == "reviewer:reviewer-1"
    assert event["new"]["reviewer"] == "reviewer-1"
    assert event["old"]["trust_score"] == initial
    assert event["new"]["trust_score"] == expected


def test_changing_and_repeating_decisions_applies_each_effect_once(review_store):
    review = lambda decision: jobs.review_job(
        7, jobs.Decision(decision=decision, reviewer="reviewer-1")
    )
    review("approved")
    assert review_store.trust == 55
    review("approved")
    assert review_store.trust == 55
    review("rejected")
    assert review_store.trust == 35
    review("hold")
    assert review_store.trust == 50
    assert review_store.review_status == "hold"


def test_changed_decision_reverses_actual_clamped_effect(review_store):
    review_store.trust = 98
    jobs.review_job(7, jobs.Decision(decision="approved", reviewer="reviewer-1"))
    assert review_store.trust == 100
    assert review_store.events[-1]["new"]["trust_effect"] == 2
    review_store.trust = 90
    jobs.review_job(7, jobs.Decision(decision="rejected", reviewer="reviewer-1"))
    assert review_store.trust == 73
    assert review_store.events[-1]["old"]["trust_score"] == 90
    assert review_store.events[-1]["new"]["trust_score"] == 73
