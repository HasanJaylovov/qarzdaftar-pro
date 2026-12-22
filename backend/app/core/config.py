from functools import lru_cache
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    app_name: str = "QarzFy V25 API"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "postgresql+asyncpg://postgres:password@localhost:5432/qarzfy"
    jwt_secret: str = "development-only-change-this-secret-before-deploy"
    jwt_issuer: str = "qarzfy-api"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    legacy_admin_base_url: str = ""
    legacy_admin_api_token: str = ""
    legacy_admin_timeout_seconds: float = 8.0

    @model_validator(mode="after")
    def validate_legacy_admin_pair(self):
        has_url = bool(self.legacy_admin_base_url.strip())
        has_token = bool(self.legacy_admin_api_token.strip())
        if has_url != has_token:
            raise ValueError("LEGACY_ADMIN_BASE_URL and LEGACY_ADMIN_API_TOKEN must be configured together")
        if has_url and not self.legacy_admin_base_url.startswith("https://"):
            raise ValueError("LEGACY_ADMIN_BASE_URL must use HTTPS")
        if self.legacy_admin_timeout_seconds <= 0:
            raise ValueError("LEGACY_ADMIN_TIMEOUT_SECONDS must be positive")
        return self

    @field_validator("jwt_secret")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        return value

    @property
    def legacy_admin_enabled(self) -> bool:
        return bool(self.legacy_admin_base_url.strip() and self.legacy_admin_api_token.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
