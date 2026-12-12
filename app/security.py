import hashlib
import secrets
from fastapi import Header, HTTPException
from app.config import settings


def hash_phone(user_id: str) -> str:
    """'whatsapp:+91...' -> salted SHA-256. Raw numbers are never stored."""
    return hashlib.sha256((settings.phone_hash_salt + user_id).encode()).hexdigest()


def _matches_configured_secret(provided: str, configured) -> bool:
    return (
        isinstance(configured, str)
        and bool(configured)
        and secrets.compare_digest(
            provided.encode("utf-8"),
            configured.encode("utf-8"),
        )
    )


def require_reviewer(x_api_key: str = Header(default="")):
    """Reviewer endpoints are for the dashboard only (F1 sends this header)."""
    if not secrets.compare_digest(
        x_api_key.encode("utf-8"),
        settings.reviewer_api_key.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Invalid reviewer key")


def require_internal_api_key(
    x_internal_api_key: str = Header(
        default="",
        alias="X-Internal-API-Key",
    ),
):
    configured_key = getattr(settings, "internal_api_key", None)
    if not _matches_configured_secret(x_internal_api_key, configured_key):
        raise HTTPException(status_code=401, detail="Unauthorized")


def require_b1_shared_secret(
    x_b1_shared_secret: str = Header(
        default="",
        alias="X-B1-Shared-Secret",
    ),
):
    configured_secret = getattr(settings, "b1_shared_secret", None)
    if not _matches_configured_secret(x_b1_shared_secret, configured_secret):
        raise HTTPException(status_code=401, detail="Unauthorized")
