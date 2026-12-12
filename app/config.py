"""Configuration loaded from environment variables or .env."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Bingo AI."""

    database_url: str = ""
    owner_api_token: str = ""
    owner_user_id: str = "owner"
    oauth_client_id: str = "bingo-gemini"
    oauth_client_secret: str = ""
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    gemini_embedding_api_key: str = ""
    gemini_embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 768
    google_drive_client_id: str = ""
    google_drive_client_secret: str = ""
    google_drive_refresh_token: str = ""
    google_drive_folder_id: str = ""
    telegram_bot_token: str = ""
    telegram_owner_chat_id: str = ""
    telegram_webhook_secret: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
