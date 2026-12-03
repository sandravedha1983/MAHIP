from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "MAHIP Backend"
    app_version: str = "1.0.0"
    debug: bool = False
    cors_origins: str = (
        "https://mahip-frontend.vercel.app,http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174"
    )

    supabase_url: str
    supabase_publishable_key: str
    supabase_server_key: str

    llm_provider: Literal["gemini"] = "gemini"
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    gemini_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    # Gemini free-tier content may be used to improve Google's products.
    # Keep clinical inputs blocked until the organization approves that use.
    gemini_allow_medical_data: bool = False

    reports_bucket: str = "medical-reports"
    images_bucket: str = "medical-images"

    xray_model_path: str = "models/checkpoints/xray_model.pt"
    xray_classes_path: str = "models/checkpoints/classes.json"
    rag_index_path: str = "data/knowledge/index.json"

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parents[2]

    @property
    def resolved_rag_index_path(self) -> Path:
        return (self.project_root / self.rag_index_path).resolve() if not Path(self.rag_index_path).is_absolute() else Path(self.rag_index_path)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_model and self.llm_provider == "gemini")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
