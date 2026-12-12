import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import llm_service


def test_extract_profile_includes_existing_draft_in_prompt(monkeypatch):
    create = MagicMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"district": "Hosur"}'))]
    ))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm_service, "create_groq_client", lambda api_key: client)
    monkeypatch.setattr(llm_service, "settings", SimpleNamespace(
        groq_api_key="test-key",
        groq_model="test-model",
    ))

    existing = {"name": "Test Candidate", "skills": ["wiring"]}
    result = llm_service.extract_profile("I live in Hosur", existing)

    prompt = create.call_args.kwargs["messages"][0]["content"]
    assert json.dumps(existing) in prompt
    assert result["district"] == "Hosur"


@pytest.mark.parametrize(("message", "expected"), [
    ("I live in Hosur. I am 25 years old.", True),
    ("I am 17 years old.", False),
    ("I have 25 years of experience.", None),
    ("I am 25. I am under 18.", None),
    ("I do not know if I am 18 or older.", None),
    ("I don't think I am 25.", None),
    ("I am 18 or older", True),
    ("I am under 18", False),
    ("मेरी उम्र 18 साल या उससे अधिक है", True),
    ("मेरी उम्र 18 साल से कम है", False),
    ("ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು", True),
    ("ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷಕ್ಕಿಂತ ಕಡಿಮೆ", False),
    ("yes", None),
])
def test_adult_status_requires_unambiguous_explicit_age(message, expected):
    assert llm_service.explicit_adult_status(message) is expected


def test_model_cannot_infer_age_from_experience(monkeypatch):
    create = MagicMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"is_adult": true}'))]
    ))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm_service, "create_groq_client", lambda api_key: client)
    monkeypatch.setattr(llm_service, "settings", SimpleNamespace(
        groq_api_key="test-key", groq_model="test-model"
    ))
    assert llm_service.extract_profile("I have 25 years of experience")["is_adult"] is None
