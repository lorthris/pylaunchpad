"""Tests for the signing-secret rules that Settings enforces at load."""

import base64
import hmac
import re
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from pylaunchpad.billing.webhooks import verify_webhook_signature
from pylaunchpad.config import (
    DEVELOPMENT_SECRET_KEY,
    SECRET_KEY_MIN_LENGTH,
    Settings,
    webhook_hmac_keys,
)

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


def test_secret_key_minimum(load):
    short = "x" * (SECRET_KEY_MIN_LENGTH - 1)
    with pytest.raises(ValidationError, match=f"SECRET_KEY must contain at least {SECRET_KEY_MIN_LENGTH}"):
        load(ENVIRONMENT="production", SECRET_KEY=short)
    for environment in ["development", "production"]:
        assert load(ENVIRONMENT=environment, SECRET_KEY=short + "x")
    assert load(ENVIRONMENT="development", SECRET_KEY=short)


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


PADDINGS = {
    "trailing space": "{} ",
    "trailing CR": "{}\r",
    "trailing newline": "{}\n",
    "leading tab": "\t{}",
    "single quotes": "'{}'",
    "double quotes": '"{}"',
    "spaced quotes": " '{}' ",
}
PUBLISHED_WEBHOOK_SECRET = PUBLISHED_WEBHOOK_SECRETS[".env.example"]
# 32 Base64 characters decode to exactly the 24-byte minimum.
REAL_WEBHOOK_SECRET = "whsec_" + "a" * 32


def _padding_message(variable: str, padding: str) -> str:
    mistake = "has leading or trailing whitespace" if padding != padding.strip() else "is wrapped in quote characters"
    return f"{variable} {mistake}, which would become part of the key"


@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
def test_padded_published_secret_key_is_refused_as_published(load, padding):
    with pytest.raises(ValidationError, match="SECRET_KEY is a published placeholder"):
        load(SECRET_KEY=padding.format(PUBLISHED_KEYS[".env.example"]), ENVIRONMENT="production")


@pytest.mark.parametrize("environment", ["development", "production"])
@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
def test_padded_secret_key_is_refused_in_every_environment(load, padding, environment):
    with pytest.raises(ValidationError, match=re.escape(_padding_message("SECRET_KEY", padding))):
        load(SECRET_KEY=padding.format(STRONG_KEY), ENVIRONMENT=environment)


@pytest.mark.parametrize("padding", [PADDINGS["trailing CR"], PADDINGS["double quotes"]], ids=["whitespace", "quotes"])
def test_padded_published_secret_key_in_development_names_the_padding(load, padding):
    with pytest.raises(ValidationError, match=re.escape(_padding_message("SECRET_KEY", padding))):
        load(SECRET_KEY=padding.format(DEVELOPMENT_SECRET_KEY), ENVIRONMENT="development")


@pytest.mark.parametrize("key", ["''", '""', "' '"])
def test_quoted_empty_secret_key_is_refused_as_empty(load, key):
    with pytest.raises(ValidationError, match="SECRET_KEY is empty. Set SECRET_KEY"):
        load(SECRET_KEY=key, ENVIRONMENT="development")


@pytest.mark.parametrize(
    "key",
    [STRONG_KEY[:20] + " inner space " + STRONG_KEY[20:], "'" + STRONG_KEY, STRONG_KEY + '"', "'" + STRONG_KEY + '"'],
    ids=["inner whitespace", "leading quote only", "trailing quote only", "mismatched quotes"],
)
def test_secret_key_with_unwrapped_quotes_or_inner_whitespace_is_accepted(load, key):
    assert load(SECRET_KEY=key, ENVIRONMENT="production").SECRET_KEY == key


@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
def test_padded_published_webhook_secret_is_refused_as_published(load, padding):
    with pytest.raises(ValidationError, match="POLAR_WEBHOOK_SECRET is a published placeholder"):
        load(
            SECRET_KEY=STRONG_KEY,
            ENVIRONMENT="production",
            POLAR_WEBHOOK_SECRET=padding.format(PUBLISHED_WEBHOOK_SECRET),
        )


@pytest.mark.parametrize("environment", ["development", "production"])
@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
def test_padded_webhook_secret_is_refused_in_every_environment(load, padding, environment):
    with pytest.raises(ValidationError, match=re.escape(_padding_message("POLAR_WEBHOOK_SECRET", padding))):
        load(SECRET_KEY=STRONG_KEY, ENVIRONMENT=environment, POLAR_WEBHOOK_SECRET=padding.format(REAL_WEBHOOK_SECRET))


@pytest.mark.parametrize("environment", ["development", "production"])
def test_whitespace_only_webhook_secret_is_refused(load, environment):
    with pytest.raises(ValidationError, match="POLAR_WEBHOOK_SECRET has leading or trailing whitespace"):
        load(SECRET_KEY=STRONG_KEY, ENVIRONMENT=environment, POLAR_WEBHOOK_SECRET="   ")


# Each of these makes verify_webhook_signature sign with a key under 24 bytes or of only zero bytes.
WEAK_WEBHOOK_SECRETS = {
    "prefix only": "whsec_",
    "padding only": "whsec_====",
    "no Base64 characters": "whsec_!!!!",
    "zero byte": "whsec_AA",
    "24 zero bytes": "whsec_" + "A" * 32,
    "22 bytes": "whsec_" + "a" * 30,
    "23 bytes": "whsec_" + base64.b64encode(bytes(range(1, 24))).decode(),
    "short decode fallback": "whsec_a",
    "short raw secret": "s" * 23,
}


@pytest.mark.parametrize("secret", WEAK_WEBHOOK_SECRETS.values(), ids=WEAK_WEBHOOK_SECRETS.keys())
def test_weak_webhook_key_is_refused_in_production(load, secret):
    with pytest.raises(ValidationError, match="POLAR_WEBHOOK_SECRET (gives a webhook signing key of|has an invalid Base64 suffix)"):
        load(SECRET_KEY=STRONG_KEY, ENVIRONMENT="production", POLAR_WEBHOOK_SECRET=secret)


@pytest.mark.parametrize("secret", WEAK_WEBHOOK_SECRETS.values(), ids=WEAK_WEBHOOK_SECRETS.keys())
def test_weak_webhook_key_is_allowed_in_development(load, secret):
    assert load(ENVIRONMENT="development", POLAR_WEBHOOK_SECRET=secret).POLAR_WEBHOOK_SECRET == secret


STRONG_WEBHOOK_SECRETS = {
    "24 bytes": REAL_WEBHOOK_SECRET,
    "32 random bytes": "whsec_" + base64.b64encode(bytes(range(1, 33))).decode(),
    # One random 24-byte key in 256 ends in a zero byte.
    "24 bytes ending in a zero byte": "whsec_" + base64.b64encode(bytes(range(1, 24)) + b"\0").decode(),
    "raw 24 characters": "s" * 24,
    "decode fallback of 31 characters": "whsec_" + "a" * 25,
}


@pytest.mark.parametrize("secret", STRONG_WEBHOOK_SECRETS.values(), ids=STRONG_WEBHOOK_SECRETS.keys())
def test_strong_webhook_key_is_accepted_in_production(load, secret):
    assert load(SECRET_KEY=STRONG_KEY, ENVIRONMENT="production", POLAR_WEBHOOK_SECRET=secret)


@pytest.mark.parametrize("legacy", [False, True])
def test_both_polar_signing_schemes(load, legacy):
    binary_key = bytes(range(32))
    secret = "whsec_" + base64.b64encode(binary_key).decode()
    settings = load(SECRET_KEY=STRONG_KEY, ENVIRONMENT="production", POLAR_WEBHOOK_SECRET=secret)
    key = secret.encode() if legacy else binary_key
    assert key in webhook_hmac_keys(settings.POLAR_WEBHOOK_SECRET)
    body = b'{"type":"test.ping"}'
    timestamp = str(int(time.time()))
    signature = hmac.digest(key, f"msg.{timestamp}.".encode() + body, "sha256")
    headers = {"webhook-id": "msg", "webhook-timestamp": timestamp,
               "webhook-signature": "v1," + base64.b64encode(signature).decode()}
    assert verify_webhook_signature(body, headers, secret)
    assert not verify_webhook_signature(body, headers, "whsec_" + "b" * 32)
    assert not verify_webhook_signature(body, headers, secret + "!")
    assert not verify_webhook_signature(body, headers, "")


@pytest.mark.parametrize(
    "env",
    [
        {"SECRET_KEY": "sentinel_value_that_must_not_reach_logs_0123456789 "},
        {"SECRET_KEY": "'sentinel_value_that_must_not_reach_logs_0123456789'"},
        {"SECRET_KEY": STRONG_KEY, "POLAR_WEBHOOK_SECRET": "whsec_sentinel_value_that_must_not_reach_logs_0123456789 "},
        {"SECRET_KEY": STRONG_KEY, "POLAR_WEBHOOK_SECRET": "sentinel_0123456789"},
    ],
    ids=["padded key", "quoted key", "padded webhook secret", "weak webhook key"],
)
def test_new_refusals_do_not_print_the_value(load, env):
    with pytest.raises(ValidationError) as refused:
        load(ENVIRONMENT="production", **env)
    message = str(refused.value)
    assert "input_value" not in message
    assert "sentinel" not in message
    assert "0123456789" not in message
