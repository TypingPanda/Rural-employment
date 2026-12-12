from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import security
from app.main import app
from app.routes import messages


@pytest.mark.parametrize(("field", "value"), [
    ("user_id", ""),
    ("user_id", " \t "),
    ("message", ""),
    ("message", " \n "),
])
def test_message_rejects_blank_inputs_before_processing(monkeypatch, field, value):
    agent = MagicMock()
    monkeypatch.setattr(messages, "run_agent", agent)
    monkeypatch.setattr(security, "settings", SimpleNamespace(b1_shared_secret="test-secret"))
    body = {"user_id": "test-user", "message": "Hello"}
    body[field] = value

    with TestClient(app) as client:
        response = client.post(
            "/process-message", json=body, headers={"X-B1-Shared-Secret": "test-secret"}
        )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    agent.assert_not_called()


def test_message_preserves_nonblank_input(monkeypatch):
    agent = MagicMock(return_value={"status": "success", "reply": "Hello"})
    monkeypatch.setattr(messages, "run_agent", agent)
    monkeypatch.setattr(security, "settings", SimpleNamespace(b1_shared_secret="test-secret"))

    with TestClient(app) as client:
        response = client.post(
            "/process-message",
            json={"user_id": "test-user", "message": " Hello ", "language": "hi"},
            headers={"X-B1-Shared-Secret": "test-secret"},
        )

    assert response.status_code == 200
    agent.assert_called_once_with("test-user", " Hello ", "hi")
