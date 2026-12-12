import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


_SECRET_PLACEHOLDERS = {
    "change-me",
    "dev-salt",
    "dev-reviewer-key",
    "your-secret-here",
    "replace-me",
    "replace_with_random_secret",
}


def _required_secret(name: str) -> str:
    value = os.getenv(name)
    if value is None or not value.strip():
        raise RuntimeError(f"Required environment variable {name} is missing or empty")

    value = value.strip()
    if value.casefold() in _SECRET_PLACEHOLDERS:
        raise RuntimeError(f"Required environment variable {name} must not be a placeholder")

    return value


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "postgresql+psycopg://rec:rec@localhost:5432/rec")
    readonly_database_url: str = os.getenv("READONLY_DATABASE_URL", "postgresql+psycopg://app_readonly:readonly_dev@localhost:5432/rec")
    phone_hash_salt: str = _required_secret("PHONE_HASH_SALT")
    reviewer_api_key: str = _required_secret("REVIEWER_API_KEY")
    internal_api_key: str = _required_secret("INTERNAL_API_KEY")
    b1_shared_secret: str = _required_secret("B1_SHARED_SECRET")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

settings = Settings()
