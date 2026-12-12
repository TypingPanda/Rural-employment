from types import SimpleNamespace
from unittest.mock import MagicMock, sentinel

from app.services import groq_client


def test_windows_client_uses_verified_system_certificate_store(monkeypatch):
    http_client = MagicMock(return_value=sentinel.http_client)
    groq = MagicMock(return_value=sentinel.groq_client)
    monkeypatch.setattr(groq_client, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(groq_client.ssl, "create_default_context", lambda: sentinel.tls_context)
    monkeypatch.setattr(groq_client, "DefaultHttpxClient", http_client)
    monkeypatch.setattr(groq_client, "Groq", groq)

    client = groq_client.create_groq_client("test-key")

    http_client.assert_called_once_with(verify=sentinel.tls_context)
    groq.assert_called_once_with(api_key="test-key", http_client=sentinel.http_client)
    assert client is sentinel.groq_client
