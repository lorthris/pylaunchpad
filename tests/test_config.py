"""Tests for the SECRET_KEY rules that Settings enforces at load."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from pylaunchpad.config import Settings

REPO_ROOT = Path(__file__).resolve().parent.parent
STRONG_KEY = "4f7c2a9e" * 8


def _published_value(relative_path: str, name: str) -> str:
    text = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    match = re.search(rf"^{name}=(\S+)$", text, re.MULTILINE)
    assert match, f"{relative_path} has no {name}= line"
    return match.group(1)


PUBLISHED_KEYS = {
    "source default": Settings.model_fields["SECRET_KEY"].default,
    ".env.example": _published_value(".env.example", "SECRET_KEY"),
    "docs/docs.html": _published_value("docs/docs.html", "SECRET_KEY"),
}
PUBLISHED_WEBHOOK_SECRETS = {
    path: _published_value(path, "POLAR_WEBHOOK_SECRET") for path in (".env.example", "docs/docs.html")
}


@pytest.fixture
def load(monkeypatch):
    """Build Settings from the given variables only, ignoring the caller's environment and any .env."""
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("POLAR_WEBHOOK_SECRET", raising=False)

    def _load(**env: str) -> Settings:
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return Settings(_env_file=None)

    return _load


@pytest.mark.parametrize("environment", ["development", "production"])
@pytest.mark.parametrize("key", ["", "   ", "\t\n"])
def test_empty_secret_key_is_refused_in_every_environment(load, key, environment):
    with pytest.raises(ValidationError, match="SECRET_KEY is empty. Set SECRET_KEY"):
        load(SECRET_KEY=key, ENVIRONMENT=environment)


def test_unset_secret_key_is_refused_in_production(load):
    with pytest.raises(ValidationError, match="SECRET_KEY is a published placeholder"):
        load(ENVIRONMENT="production")


# "staging" is not a known development mode, so it must be refused rather than allowed.
@pytest.mark.parametrize("environment", ["production", "staging"])
@pytest.mark.parametrize("key", PUBLISHED_KEYS.values(), ids=PUBLISHED_KEYS.keys())
def test_published_secret_key_is_refused_outside_development(load, key, environment):
    with pytest.raises(ValidationError, match="SECRET_KEY is a published placeholder"):
        load(SECRET_KEY=key, ENVIRONMENT=environment)


@pytest.mark.parametrize("environment", ["production", "staging"])
@pytest.mark.parametrize("secret", PUBLISHED_WEBHOOK_SECRETS.values(), ids=PUBLISHED_WEBHOOK_SECRETS.keys())
def test_published_webhook_secret_is_refused_outside_development(load, secret, environment):
    with pytest.raises(ValidationError, match="POLAR_WEBHOOK_SECRET is a published placeholder"):
        load(SECRET_KEY=STRONG_KEY, ENVIRONMENT=environment, POLAR_WEBHOOK_SECRET=secret)


@pytest.mark.parametrize("secret", PUBLISHED_WEBHOOK_SECRETS.values(), ids=PUBLISHED_WEBHOOK_SECRETS.keys())
def test_published_webhook_secret_is_allowed_in_development(load, secret):
    assert load(POLAR_WEBHOOK_SECRET=secret).POLAR_WEBHOOK_SECRET == secret


@pytest.mark.parametrize("secret", ["", "whsec_" + "a" * 32])
def test_empty_or_real_webhook_secret_is_accepted_in_production(load, secret):
    assert load(SECRET_KEY=STRONG_KEY, ENVIRONMENT="production", POLAR_WEBHOOK_SECRET=secret)


def test_refusal_does_not_print_other_settings_values(load):
    # The validator sees every loaded value; without hidden input, pydantic prints the head and tail of them.
    sentinel = "whsec_sentinel_value_that_must_not_reach_logs_0123456789"
    with pytest.raises(ValidationError) as refused:
        load(ENVIRONMENT="production", POLAR_WEBHOOK_SECRET=sentinel)
    message = str(refused.value)
    assert "input_value" not in message
    assert sentinel[-12:] not in message


def test_strong_secret_key_is_accepted_in_production(load):
    assert load(SECRET_KEY=STRONG_KEY, ENVIRONMENT="production").SECRET_KEY == STRONG_KEY


def test_local_development_uses_the_default_key_with_no_setup(load):
    settings = load()
    assert settings.ENVIRONMENT == "development"
    assert settings.SECRET_KEY == PUBLISHED_KEYS["source default"]


@pytest.mark.parametrize("environment", ["development", "testing"])
@pytest.mark.parametrize("key", PUBLISHED_KEYS.values(), ids=PUBLISHED_KEYS.keys())
def test_published_secret_key_is_allowed_in_development_modes(load, key, environment):
    assert load(SECRET_KEY=key, ENVIRONMENT=environment).SECRET_KEY == key
