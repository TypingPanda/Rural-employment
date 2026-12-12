from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.services import agent_service
from app.services import llm_service


@pytest.mark.parametrize("model_reply", ["What is your minimum pay?", None])
@pytest.mark.parametrize("is_adult", [True, False])
def test_followup_answers_update_pending_profile(monkeypatch, model_reply, is_adult):
    draft = {
        "name": "Test Candidate",
        "skills": ["wiring"],
        "experience_years": 2,
        "district": None,
        "preferred_job": None,
        "is_adult": None,
    }

    def create(**kwargs):
        message = SimpleNamespace(tool_calls=None, content=model_reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(agent_service, "settings", SimpleNamespace(
        groq_api_key="test-key", groq_model="test-model"
    ))
    monkeypatch.setattr(agent_service, "create_groq_client", lambda api_key: client)
    monkeypatch.setattr(agent_service, "get_pending", lambda phone_hash: dict(draft))
    monkeypatch.setattr(agent_service, "hash_phone", lambda user_id: "test-hash")
    monkeypatch.setattr(agent_service, "extract_profile", lambda message, existing: {
        "district": "Hosur", "preferred_job": "electrician", "is_adult": is_adult
    })

    def save_draft(phone_hash, updated):
        draft.update(updated)
        return {"draft": dict(draft)}

    monkeypatch.setattr(agent_service, "save_draft", save_draft)
    monkeypatch.setattr(agent_service, "log_tool", lambda *args: None)

    result = agent_service.process_message(
        "test-user",
        "I live in Hosur, want electrical work, and am 25."
        if is_adult else "I live in Hosur, want electrical work, and am 16.",
    )

    assert result["draft_profile"]["name"] == "Test Candidate"
    assert result["draft_profile"]["district"] == "Hosur"
    assert result["draft_profile"]["preferred_job"] == "electrician"
    assert result["draft_profile"]["is_adult"] is is_adult
    assert result["needs_confirmation"] is is_adult
    if is_adult:
        assert "Hosur" in result["reply"]
        assert "yes" in result["reply"].lower()
    else:
        assert "18 or older" in result["reply"]


def test_unchanged_pending_profile_is_not_saved_again(monkeypatch):
    draft = {"name": "Test Candidate", "skills": ["wiring"], "district": "Hosur"}
    save = MagicMock()
    monkeypatch.setattr(agent_service, "get_pending", lambda phone_hash: draft)
    monkeypatch.setattr(agent_service, "extract_profile", lambda message, existing: {
        "name": None, "skills": [], "district": None
    })
    monkeypatch.setattr(agent_service, "save_draft", save)

    result = agent_service.run_tool("save_profile", "test-hash", "hello", 0)

    save.assert_not_called()
    assert result["draft"] == draft


@pytest.mark.parametrize(("language", "affirmative", "age_instruction"), [
    ("en", "yes", "I am 18 or older"),
    ("hi", "हाँ", "मेरी उम्र 18 साल या उससे अधिक है"),
    ("kn", "ಹೌದು", "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು"),
])
def test_ambiguous_yes_never_counts_as_age_or_consent(
    monkeypatch, language, affirmative, age_instruction
):
    draft = {
        "name": "Test", "skills": ["wiring"], "experience_years": 2,
        "district": "Hosur", "preferred_job": "electrician", "is_adult": None,
    }
    confirm = MagicMock()
    monkeypatch.setattr(agent_service, "hash_phone", lambda user_id: "hash")
    monkeypatch.setattr(agent_service, "get_pending", lambda phone_hash: draft)
    monkeypatch.setattr(agent_service, "confirm_profile", confirm)

    result = agent_service.process_message("test-user", affirmative, language)

    assert age_instruction in result["reply"]
    assert not result.get("needs_confirmation", False)
    assert draft["is_adult"] is None
    confirm.assert_not_called()


@pytest.mark.parametrize(("language", "affirmative", "label", "saved"), [
    ("en", "yes", "Name", "saved successfully"),
    ("hi", "हाँ", "नाम", "सहेज"),
    ("kn", "ಹೌದು", "ಹೆಸರು", "ಉಳಿಸಲಾಗಿದೆ"),
])
def test_localized_review_and_confirmation(monkeypatch, language, affirmative, label, saved):
    draft = {
        "name": "Test", "skills": ["wiring"], "experience_years": 2,
        "district": "Hosur", "preferred_job": "electrician", "is_adult": True,
    }
    confirm = MagicMock(return_value={"status": "saved"})
    monkeypatch.setattr(agent_service, "hash_phone", lambda user_id: "hash")
    monkeypatch.setattr(agent_service, "get_pending", lambda phone_hash: draft)
    monkeypatch.setattr(agent_service, "confirm_profile", confirm)

    review = agent_service.process_message("test-user", "find jobs", language)
    assert label in review["reply"]
    assert review["needs_confirmation"] is True
    assert "Hosur" in review["reply"]
    confirm.assert_not_called()

    result = agent_service.process_message("test-user", affirmative, language)
    assert saved in result["reply"]
    confirm.assert_called_once_with("hash")


@pytest.mark.parametrize(("language", "affirmative", "age_answer", "review_label"), [
    ("en", "yes", "I am 18 or older", "Name"),
    ("hi", "हाँ", "मेरी उम्र 18 साल या उससे अधिक है", "नाम"),
    ("kn", "ಹೌದು", "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು", "ಹೆಸರು"),
])
def test_api_keeps_age_answer_separate_from_consent(
    monkeypatch, language, affirmative, age_answer, review_label
):
    from app.main import app
    from app.security import require_b1_shared_secret

    draft = {
        "name": "Test", "skills": ["wiring"], "experience_years": 2,
        "district": "Hosur", "preferred_job": "electrician", "is_adult": None,
    }
    confirm = MagicMock(return_value={"status": "saved"})
    model_reply = SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(tool_calls=None, content="Continue", model_dump=lambda **kw: {})
    )])
    model_client = SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=lambda **kw: model_reply)
    ))
    extraction_reply = SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content='{"is_adult": null}')
    )])
    extraction_client = SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=lambda **kw: extraction_reply)
    ))
    monkeypatch.setattr(agent_service, "settings", SimpleNamespace(
        groq_api_key="test-key", groq_model="test-model"
    ))
    monkeypatch.setattr(llm_service, "settings", SimpleNamespace(
        groq_api_key="test-key", groq_model="test-model"
    ))
    monkeypatch.setattr(agent_service, "create_groq_client", lambda api_key: model_client)
    monkeypatch.setattr(llm_service, "create_groq_client", lambda api_key: extraction_client)
    monkeypatch.setattr(agent_service, "hash_phone", lambda user_id: "hash")
    monkeypatch.setattr(agent_service, "get_pending", lambda phone_hash: dict(draft))
    monkeypatch.setattr(agent_service, "confirm_profile", confirm)
    monkeypatch.setattr(agent_service, "log_tool", lambda *args: None)

    def save_draft(phone_hash, updated):
        draft.update(updated)
        return {"draft": dict(draft)}

    monkeypatch.setattr(agent_service, "save_draft", save_draft)
    monkeypatch.setitem(app.dependency_overrides, require_b1_shared_secret, lambda: None)

    with TestClient(app) as client:
        def send(message):
            response = client.post("/process-message", json={
                "user_id": "test-user", "message": message, "language": language
            })
            assert response.status_code == 200
            return response.json()

        assert age_answer in send(affirmative)["reply"]
        confirm.assert_not_called()
        review = send(age_answer)
        assert review["needs_confirmation"] is True
        assert review_label in review["reply"]
        confirm.assert_not_called()
        assert send(affirmative)["status"] == "success"
        confirm.assert_called_once_with("hash")
