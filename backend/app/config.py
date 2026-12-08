from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./tradeguardian.db"
    frontend_origin: str = "http://localhost:3000"
    session_cookie_secure: bool = False
    session_ttl_hours: int = 12
    invitation_ttl_hours: int = 72

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("frontend_origin")
    @classmethod
    def validate_frontend_origin(cls, value: str) -> str:
        value = value.rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
            raise ValueError("FRONTEND_ORIGIN must be an HTTP(S) origin without a path")
        return value

    @field_validator("session_ttl_hours")
    @classmethod
    def validate_session_ttl(cls, value: int) -> int:
        if not 1 <= value <= 720:
            raise ValueError("SESSION_TTL_HOURS must be between 1 and 720")
        return value

    @field_validator("invitation_ttl_hours")
    @classmethod
    def validate_invitation_ttl(cls, value: int) -> int:
        if not 1 <= value <= 168:
            raise ValueError("INVITATION_TTL_HOURS must be between 1 and 168")
        return value

    @model_validator(mode="after")
    def require_secure_cookie_for_https(self) -> "Settings":
        if self.frontend_origin.startswith("https://") and not self.session_cookie_secure:
            raise ValueError("SESSION_COOKIE_SECURE must be true when FRONTEND_ORIGIN uses HTTPS")
        return self


settings = Settings()
