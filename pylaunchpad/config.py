"""Application configuration settings for PyLaunchpad."""

from typing import List, Optional
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEVELOPMENT_SECRET_KEY = "pylaunchpad_insecure_development_secret_key_replace_in_prod"

# Published in the source, .env.example and docs/docs.html, so anyone can sign with them.
PUBLIC_SECRET_KEYS = frozenset({
    DEVELOPMENT_SECRET_KEY,
    "replace_this_with_a_cryptographically_secure_random_string",
    "generate_a_secure_production_secret_key_here",
})
PUBLIC_WEBHOOK_SECRETS = frozenset({
    "whsec_your_webhook_signing_secret_here",
    "whsec_...",
})
PLACEHOLDER_ENVIRONMENTS = frozenset({"development", "testing"})

_SET_KEY_HINT = (
    "Set SECRET_KEY to a random value, for example the output of "
    "python -c \"import secrets; print(secrets.token_hex(32))\"."
)


class Settings(BaseSettings):
    """Central configuration for application runtime, security, and billing."""

    # Application settings
    APP_NAME: str = "PyLaunchpad"
    APP_VERSION: str = "1.0.4"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # Security and authentication
    SECRET_KEY: str = Field(
        default=DEVELOPMENT_SECRET_KEY,
        description="Cryptographic secret key for signing JWT tokens and sessions",
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Database
    DATABASE_URL: str = Field(
        default="sqlite:///./pylaunchpad.db",
        description="Database connection URL. SQLite default for zero-setup, PostgreSQL ready.",
    )

    # Polar.sh Merchant of Record billing
    POLAR_ACCESS_TOKEN: Optional[str] = None
    POLAR_ORGANIZATION_ID: Optional[str] = None
    POLAR_WEBHOOK_SECRET: Optional[str] = None
    POLAR_ENVIRONMENT: str = "sandbox"  # 'sandbox' or 'production'

    # CORS and security headers
    CORS_ORIGINS: List[str] = ["*"]

    # Rate limiting defaults
    DEFAULT_RATE_LIMIT_PER_MINUTE: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    @model_validator(mode="after")
    def _refuse_unusable_signing_secrets(self) -> "Settings":
        if not self.SECRET_KEY.strip():
            raise ValueError(f"SECRET_KEY is empty. {_SET_KEY_HINT}")
        if self.ENVIRONMENT in PLACEHOLDER_ENVIRONMENTS:
            return self
        refusal = (
            f"is a published placeholder, which ENVIRONMENT={self.ENVIRONMENT!r} does not allow."
        )
        if self.SECRET_KEY in PUBLIC_SECRET_KEYS:
            raise ValueError(
                f"SECRET_KEY {refusal} {_SET_KEY_HINT} "
                "For local development set ENVIRONMENT=development."
            )
        if self.POLAR_WEBHOOK_SECRET in PUBLIC_WEBHOOK_SECRETS:
            raise ValueError(
                f"POLAR_WEBHOOK_SECRET {refusal} Set it to the signing secret of your Polar "
                "webhook, or leave it empty to refuse every webhook."
            )
        return self


settings = Settings()
