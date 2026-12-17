"""Application settings loaded from environment variables / .env."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent  # contactProfileAgent/


class Settings(BaseSettings):
    """Runtime configuration for the Contact Profile Agent backend."""

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 1

    database_path: str = "data/crm.db"
    frontend_origin: str = "http://localhost:5173"

    @property
    def resolved_db_path(self) -> Path:
        """Resolve database path relative to backend/ if not absolute."""
        p = Path(self.database_path)
        return p if p.is_absolute() else BASE_DIR / p


settings = Settings()
