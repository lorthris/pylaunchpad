"""Application configuration settings for PyLaunchpad."""

import base64
import re
from typing import List, Optional
from pydantic import EmailStr, Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from pylaunchpad import __version__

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

# The Standard Webhooks minimum for a symmetric signing secret.
WEBHOOK_KEY_MIN_BYTES = 24
SECRET_KEY_MIN_LENGTH = 32

_SET_KEY_HINT = (
    "Set SECRET_KEY to a random value, for example the output of "
    "python -c \"import secrets; print(secrets.token_hex(32))\"."
)
_QUOTES = ("'", '"')


def webhook_hmac_keys(secret: str) -> tuple[bytes, ...]:
    raw = secret.encode("utf-8")
    if not secret.startswith("whsec_"):
        return (raw,)
    encoded = secret.removeprefix("whsec_")
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", encoded):
        raise ValueError("POLAR_WEBHOOK_SECRET has an invalid Base64 suffix.")
    # Some legacy secrets contain Base64 characters but cannot encode a byte string.
    if "=" not in encoded and len(encoded) % 4 == 1:
        return (raw,)
    padded = encoded if "=" in encoded else encoded + "=" * (-len(encoded) % 4)
    try:
        decoded = base64.b64decode(padded, validate=True)
    except ValueError:
        raise ValueError("POLAR_WEBHOOK_SECRET has an invalid Base64 suffix.") from None
    return decoded, raw


def _unwrapped(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in _QUOTES:
        value = value[1:-1].strip()
    return value


def _padding_mistake(value: str) -> Optional[str]:
    if value != value.strip():
        return "has leading or trailing whitespace, which would become part of the key. Remove it"
    if value != _unwrapped(value):
        return "is wrapped in quote characters, which would become part of the key. Remove them"
    return None


class Settings(BaseSettings):
    """Central configuration for application runtime, security, and billing."""

    # Application settings
    APP_NAME: str = "PyLaunchpad"
    APP_VERSION: str = __version__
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

    RECOVERY_BASE_URL: Optional[HttpUrl] = None
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = Field(default=465, ge=1, le=65535)
    SMTP_FROM: Optional[EmailStr] = None
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[SecretStr] = None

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
        # Messages name the variable and the mistake, never the value.
        placeholders_allowed = self.ENVIRONMENT in PLACEHOLDER_ENVIRONMENTS
        if self.RECOVERY_BASE_URL and self.RECOVERY_BASE_URL.scheme != "https" and not placeholders_allowed:
            raise ValueError("RECOVERY_BASE_URL must use HTTPS in production.")
        placeholder_refusal = (
            f"is a published placeholder, which ENVIRONMENT={self.ENVIRONMENT!r} does not allow."
        )
        set_webhook_hint = (
            "Set it to the signing secret of your Polar webhook, "
            "or leave it empty to refuse every webhook."
        )

        if not _unwrapped(self.SECRET_KEY):
            raise ValueError(f"SECRET_KEY is empty. {_SET_KEY_HINT}")
        if not placeholders_allowed and _unwrapped(self.SECRET_KEY) in PUBLIC_SECRET_KEYS:
            raise ValueError(
                f"SECRET_KEY {placeholder_refusal} {_SET_KEY_HINT} "
                "For local development set ENVIRONMENT=development."
            )
        key_mistake = _padding_mistake(self.SECRET_KEY)
        if key_mistake:
            raise ValueError(f"SECRET_KEY {key_mistake}.")

        if not placeholders_allowed and len(self.SECRET_KEY) < SECRET_KEY_MIN_LENGTH:
            raise ValueError(f"SECRET_KEY must contain at least {SECRET_KEY_MIN_LENGTH} characters. {_SET_KEY_HINT}")

        webhook_secret = self.POLAR_WEBHOOK_SECRET
        if not webhook_secret:
            return self
        if not placeholders_allowed and _unwrapped(webhook_secret) in PUBLIC_WEBHOOK_SECRETS:
            raise ValueError(f"POLAR_WEBHOOK_SECRET {placeholder_refusal} {set_webhook_hint}")
        webhook_mistake = _padding_mistake(webhook_secret)
        if webhook_mistake:
            raise ValueError(f"POLAR_WEBHOOK_SECRET {webhook_mistake}.")
        if placeholders_allowed:
            return self
        for hmac_key in webhook_hmac_keys(webhook_secret):
            if len(hmac_key) < WEBHOOK_KEY_MIN_BYTES:
                raise ValueError(
                    f"POLAR_WEBHOOK_SECRET gives a webhook signing key of {len(hmac_key)} bytes, "
                    f"under the {WEBHOOK_KEY_MIN_BYTES} needed to stop forged webhooks, which "
                    f"ENVIRONMENT={self.ENVIRONMENT!r} does not allow. {set_webhook_hint}"
                )
            # HMAC pads a short key with zero bytes, so a key of only zero bytes signs like the empty key.
            if not hmac_key.strip(b"\0"):
                raise ValueError(
                    "POLAR_WEBHOOK_SECRET gives a webhook signing key of only zero bytes, which signs "
                    f"like an empty key, so ENVIRONMENT={self.ENVIRONMENT!r} does not allow it. {set_webhook_hint}"
                )
        return self


settings = Settings()
