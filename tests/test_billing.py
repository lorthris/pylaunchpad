"""Automated tests for Polar.sh webhook signature verification and billing workflows."""

import base64
import hashlib
import hmac
import json
import time
import pytest
from pylaunchpad.config import settings, webhook_hmac_keys
from pylaunchpad.billing.webhooks import verify_webhook_signature
from pylaunchpad.models.user import User
from pylaunchpad.models.billing import Order, Subscription


def _generate_valid_webhook_headers(body_bytes: bytes, secret: str, timestamp_offset: int = 0) -> dict:
    """Helper to craft valid Standard Webhook / Svix signature headers."""
    msg_id = "msg_test_123456"
    msg_timestamp = str(int(time.time()) + timestamp_offset)

    secret_bytes = webhook_hmac_keys(secret)[0]
    signed_payload = f"{msg_id}.{msg_timestamp}.".encode("utf-8") + body_bytes
    signature = base64.b64encode(
        hmac.new(secret_bytes, signed_payload, hashlib.sha256).digest()
    ).decode("utf-8")

    return {
        "webhook-id": msg_id,
        "webhook-timestamp": msg_timestamp,
        "webhook-signature": f"v1,{signature}",
        "Content-Type": "application/json",
    }


def test_webhook_signature_verification_success():
    """Verify that a properly signed payload validates successfully."""
    payload = json.dumps({"type": "test.ping", "data": {}}).encode("utf-8")
    secret = settings.POLAR_WEBHOOK_SECRET
    headers = _generate_valid_webhook_headers(payload, secret)

    assert verify_webhook_signature(body=payload, headers=headers, secret=secret) is True


def test_webhook_signature_verification_tampered_payload():
    """Verify that payload tampering causes signature check to fail."""
    payload = json.dumps({"type": "test.ping", "data": {}}).encode("utf-8")
    secret = settings.POLAR_WEBHOOK_SECRET
    headers = _generate_valid_webhook_headers(payload, secret)

    tampered_payload = json.dumps({"type": "test.tampered", "data": {}}).encode("utf-8")
    assert verify_webhook_signature(body=tampered_payload, headers=headers, secret=secret) is False


def test_webhook_signature_verification_replay_attack():
    """Verify that stale timestamps (> 300s) are rejected."""
    payload = json.dumps({"type": "test.ping", "data": {}}).encode("utf-8")
    secret = settings.POLAR_WEBHOOK_SECRET
    # Stale timestamp: 10 minutes in the past
    headers = _generate_valid_webhook_headers(payload, secret, timestamp_offset=-600)

    assert verify_webhook_signature(body=payload, headers=headers, secret=secret) is False


def test_order_created_webhook_endpoint(client, db_session):
    """Test full order.created webhook processing via API endpoint."""
    order_data = {
        "type": "order.created",
        "data": {
            "id": "order_polar_987654",
            "customer": {
                "id": "cust_12345",
                "email": "customer@indiebuilder.com",
            },
            "product": {
                "id": "prod_pylaunchpad_pro",
                "name": "PyLaunchpad Pro Licence",
            },
            "amount": 2900,
            "currency": "usd",
        },
    }
    body_bytes = json.dumps(order_data).encode("utf-8")
    headers = _generate_valid_webhook_headers(body_bytes, settings.POLAR_WEBHOOK_SECRET)

    response = client.post("/api/v1/webhooks/polar", content=body_bytes, headers=headers)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "received"
    assert res_data["event_type"] == "order.created"

    # Verify user and order were created in database
    user = db_session.query(User).filter(User.email == "customer@indiebuilder.com").first()
    assert user is not None
    assert user.polar_customer_id == "cust_12345"

    order = db_session.query(Order).filter(Order.polar_order_id == "order_polar_987654").first()
    assert order is not None
    assert order.amount == 2900
    assert order.product_name == "PyLaunchpad Pro Licence"
    assert order.user_id == user.id


def test_subscription_lifecycle_webhook(client, db_session):
    """Test subscription creation and cancellation webhook events."""
    # 1. subscription.active
    sub_data = {
        "type": "subscription.active",
        "data": {
            "id": "sub_polar_abc123",
            "customer": {
                "id": "cust_sub_555",
                "email": "subscriber@domain.com",
            },
            "product_id": "prod_pro_plan",
            "status": "active",
        },
    }
    body_bytes = json.dumps(sub_data).encode("utf-8")
    headers = _generate_valid_webhook_headers(body_bytes, settings.POLAR_WEBHOOK_SECRET)

    res = client.post("/api/v1/webhooks/polar", content=body_bytes, headers=headers)
    assert res.status_code == 200

    sub = db_session.query(Subscription).filter(Subscription.polar_subscription_id == "sub_polar_abc123").first()
    assert sub is not None
    assert sub.status == "active"

    # 2. subscription.canceled
    cancel_data = {
        "type": "subscription.canceled",
        "data": {
            "id": "sub_polar_abc123",
            "status": "canceled",
        },
    }
    body_bytes_cancel = json.dumps(cancel_data).encode("utf-8")
    headers_cancel = _generate_valid_webhook_headers(body_bytes_cancel, settings.POLAR_WEBHOOK_SECRET)

    res_cancel = client.post("/api/v1/webhooks/polar", content=body_bytes_cancel, headers=headers_cancel)
    assert res_cancel.status_code == 200

    db_session.refresh(sub)
    assert sub.status == "canceled"


def _post_processed_webhook(client, event: dict) -> None:
    body = json.dumps(event).encode("utf-8")
    headers = _generate_valid_webhook_headers(body, settings.POLAR_WEBHOOK_SECRET)
    response = client.post("/api/v1/webhooks/polar", content=body, headers=headers)
    # The route answers 200 even when dispatch ignores the event or reports an error.
    assert response.status_code == 200
    assert response.json()["result"]["status"] == "success"


def _order_event(order_id: str, email: str) -> dict:
    return {
        "type": "order.created",
        "data": {
            "id": order_id,
            "customer": {"id": f"cust_{order_id}", "email": email},
            "product": {"id": "prod_pro", "name": "Pro"},
            "amount": 2900,
            "currency": "usd",
        },
    }


def _email_derived_password(email: str) -> str:
    return base64.b64encode(hashlib.sha256(email.encode()).digest()).decode()


def test_webhook_created_account_cannot_sign_in_with_email_derived_password(client, db_session):
    email = "buyer@outsider-knows.com"
    _post_processed_webhook(client, _order_event("order_derive_1", email))

    user = db_session.query(User).filter(User.email == email).first()
    assert user is not None
    assert user.polar_customer_id == "cust_order_derive_1"
    order = db_session.query(Order).filter(Order.polar_order_id == "order_derive_1").first()
    assert order is not None and order.user_id == user.id

    derived = _email_derived_password(email)
    json_login = client.post("/api/v1/auth/login", json={"email": email, "password": derived})
    assert json_login.status_code == 401
    form_login = client.post("/api/v1/auth/token", data={"username": email, "password": derived})
    assert form_login.status_code == 401
    # Registering cannot take over the account either; there is no claim flow.
    register = client.post("/api/v1/auth/register", json={"email": email, "password": "attacker-pw-123"})
    assert register.status_code == 400


def test_repeat_webhooks_for_same_email_do_not_reset_password(client, db_session):
    email = "repeat@buyer.com"
    _post_processed_webhook(client, _order_event("order_repeat_1", email))
    user = db_session.query(User).filter(User.email == email).first()
    first_hash = user.hashed_password

    _post_processed_webhook(client, _order_event("order_repeat_2", email))
    sub_event = {
        "type": "subscription.active",
        "data": {"id": "sub_repeat_1", "customer": {"email": email}, "product_id": "p", "status": "active"},
    }
    _post_processed_webhook(client, sub_event)

    db_session.refresh(user)
    subscriptions = db_session.query(Subscription).filter(Subscription.polar_subscription_id == "sub_repeat_1").all()
    assert [s.user_id for s in subscriptions] == [user.id]
    assert user.hashed_password == first_hash
    assert db_session.query(Order).filter(Order.user_id == user.id).count() == 2
    assert db_session.query(User).filter(User.email == email).count() == 1


def test_webhook_for_registered_user_keeps_their_password(client, db_session):
    email = "registered@buyer.com"
    password = "their-own-password-1"
    assert client.post("/api/v1/auth/register", json={"email": email, "password": password}).status_code == 201
    user = db_session.query(User).filter(User.email == email).first()
    registered_hash = user.hashed_password

    _post_processed_webhook(client, _order_event("order_registered_1", email))

    db_session.refresh(user)
    assert user.hashed_password == registered_hash
    assert db_session.query(Order).filter(Order.polar_order_id == "order_registered_1").one().user_id == user.id
    assert client.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code == 200


def _no_headers(body: bytes) -> dict:
    return {"Content-Type": "application/json"}


def _wrong_signature(body: bytes) -> dict:
    headers = _generate_valid_webhook_headers(body, settings.POLAR_WEBHOOK_SECRET)
    headers["webhook-signature"] = "v1," + base64.b64encode(b"\x00" * 32).decode()
    return headers


def _stale_timestamp(body: bytes) -> dict:
    return _generate_valid_webhook_headers(body, settings.POLAR_WEBHOOK_SECRET, timestamp_offset=-600)


def _signed_with_other_secret(body: bytes) -> dict:
    return _generate_valid_webhook_headers(body, "whsec_" + base64.b64encode(b"not-the-secret").decode())


@pytest.mark.parametrize(
    "make_headers", [_no_headers, _wrong_signature, _stale_timestamp, _signed_with_other_secret]
)
def test_rejected_webhook_never_reaches_user_creation(client, db_session, make_headers):
    email = "unsigned@attacker.com"
    body = json.dumps(_order_event("order_unsigned_1", email)).encode("utf-8")

    response = client.post("/api/v1/webhooks/polar", content=body, headers=make_headers(body))

    assert db_session.query(User).filter(User.email == email).count() == 0
    assert db_session.query(Order).filter(Order.polar_order_id == "order_unsigned_1").count() == 0
    assert response.status_code == 403


def test_webhook_rejected_when_secret_unconfigured(client, db_session, monkeypatch):
    email = "nosecret@attacker.com"
    body = json.dumps(_order_event("order_nosecret_1", email)).encode("utf-8")
    headers = _generate_valid_webhook_headers(body, settings.POLAR_WEBHOOK_SECRET)
    monkeypatch.setattr(settings, "POLAR_WEBHOOK_SECRET", None)

    response = client.post("/api/v1/webhooks/polar", content=body, headers=headers)

    assert db_session.query(User).filter(User.email == email).count() == 0
    assert db_session.query(Order).filter(Order.polar_order_id == "order_nosecret_1").count() == 0
    assert response.status_code == 403


def test_validate_license_endpoint(client, monkeypatch):
    """Verify license key validation API endpoint."""
    async def mock_validate_success(key: str):
        return {
            "valid": True,
            "status": "granted",
            "message": "License key is valid and active",
            "data": {"id": "lic_123", "status": "granted"},
        }

    async def mock_validate_invalid(key: str):
        return {
            "valid": False,
            "status": "not_found",
            "message": "License key was not found",
            "data": None,
        }

    from pylaunchpad.api.v1.billing import polar_client

    # Test valid key
    monkeypatch.setattr(polar_client, "validate_license_key", mock_validate_success)
    res = client.post("/api/v1/billing/license/validate", json={"key": "PYLP-VALID-KEY"})
    assert res.status_code == 200
    data = res.json()
    assert data["valid"] is True
    assert data["status"] == "granted"

    # Test invalid key
    monkeypatch.setattr(polar_client, "validate_license_key", mock_validate_invalid)
    res_invalid = client.post("/api/v1/billing/license/validate", json={"key": "PYLP-INVALID-KEY"})
    assert res_invalid.status_code == 200
    data_invalid = res_invalid.json()
    assert data_invalid["valid"] is False
    assert data_invalid["status"] == "not_found"

def test_concurrent_first_purchase_uses_committed_user(tmp_path):
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session

    from pylaunchpad.billing.webhooks import process_webhook_event
    from pylaunchpad.database import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'billing.db'}")
    Base.metadata.create_all(engine)
    purchase = _order_event("first", "buyer@example.com")
    with Session(engine) as losing, Session(engine) as winning:
        @event.listens_for(losing, "before_flush", once=True)
        def first_delivery(*_):
            other = _order_event("other", "buyer@example.com")
            other["data"]["customer"] = purchase["data"]["customer"]
            assert process_webhook_event(other["type"], other["data"], winning)["status"] == "success"

        assert process_webhook_event(purchase["type"], purchase["data"], losing)["status"] == "success"
        user = losing.query(User).one()
        assert {order.polar_order_id for order in user.orders} == {"first", "other"}
    engine.dispose()

def test_buyer_can_set_password_once(client, db_session, monkeypatch):
    from pylaunchpad.auth import recovery

    monkeypatch.setattr(settings, "RECOVERY_BASE_URL", "https://app.example.com")
    monkeypatch.setattr(settings, "SMTP_FROM", "support@example.com")
    monkeypatch.setattr(settings, "SMTP_HOST", "mail.example.com")
    from unittest.mock import MagicMock

    smtp = MagicMock()
    monkeypatch.setattr(recovery.smtplib, "SMTP_SSL", smtp)
    email = "direct@example.com"
    _post_processed_webhook(client, _order_event("direct", email))
    assert client.get("/reset-password").status_code == 200
    send = "/api/v1/auth/forgot-password"
    for address in ["unknown@example.com", email, email]:
        assert client.post(send, json={"email": address}).status_code == 202
    send_message = smtp.return_value.__enter__.return_value.send_message
    send_message.assert_called_once()
    message = send_message.call_args.args[0]
    link = message.get_content().strip().splitlines()[-1]
    assert message["From"] == settings.SMTP_FROM
    assert message["To"] == email and link.startswith("https://app.example.com/reset-password#")
    payload = {"token": link.split("#")[1], "password": "a new password"}
    reset = "/api/v1/auth/reset-password"
    with monkeypatch.context() as clock:
        clock.setattr(recovery.time, "time", lambda: int(payload["token"].split(".")[1]) + 1)
        assert client.post(reset, json=payload).status_code == 400
    assert client.post(reset, json=payload).status_code == 204
    assert client.post(reset, json=payload).status_code == 400
    assert client.post("/api/v1/auth/login", json={"email": email, "password": payload["password"]}).status_code == 200
    assert db_session.query(User).filter_by(email=email).one().is_verified

def test_purchase_waits_for_mailbox_owner(client, db_session, monkeypatch):
    from pylaunchpad.auth import recovery
    from pylaunchpad.models.apikey import APIKey

    monkeypatch.setattr(settings, "RECOVERY_BASE_URL", "https://app.example.com")
    email = "held@example.com"
    credentials = {"email": email, "password": "original password"}
    assert client.post("/api/v1/auth/register", json=credentials).status_code == 201

    def sign_in():
        token = client.post("/api/v1/auth/login", json=credentials).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    old_session = sign_in()
    assert client.post("/api/v1/apikeys", headers=old_session, json={"name": "old"}).status_code == 201
    _post_processed_webhook(client, _order_event("held", email))
    for method, path in [("GET", "orders"), ("GET", "subscriptions"), ("POST", "portal"), ("POST", "checkout")]:
        response = client.request(method, "/api/v1/billing/" + path, headers=old_session, json={"product_id": "p"})
        assert response.status_code == 403
    user = db_session.query(User).filter_by(email=email).one()
    link = recovery.reserve_link(user, db_session)
    credentials["password"] = "mailbox owner's password"
    assert client.post("/api/v1/auth/reset-password", json={
        "token": link.split("#")[1], "password": credentials["password"]
    }).status_code == 204
    assert client.get("/api/v1/billing/orders", headers=old_session).status_code == 401
    assert not db_session.query(APIKey).filter_by(user_id=user.id).one().is_active
    current_session = sign_in()
    assert client.get("/api/v1/billing/orders", headers=current_session).json()[0]["polar_order_id"] == "held"
    user.is_active = False
    db_session.commit()
    for method, path, body in [
        ("GET", "auth/me", None), ("GET", "apikeys", None), ("POST", "apikeys", {"name": "x"}),
        ("DELETE", "apikeys/1", None), ("GET", "billing/orders", None), ("GET", "billing/subscriptions", None),
        ("POST", "billing/checkout", {"product_id": "p"}), ("POST", "billing/portal", None),
    ]:
        assert client.request(method, "/api/v1/" + path, headers=current_session, json=body).status_code == 403

def test_legacy_repair_only_rotates_affected_passwords(db_session):
    from pylaunchpad.auth.repair import repair_legacy_passwords
    from pylaunchpad.auth.security import hash_password, verify_password

    email = "older@example.com"
    legacy = _email_derived_password(email)
    old = User(email=email, hashed_password=hash_password(legacy))
    chosen = User(email="registered@example.com", hashed_password=hash_password("chosen password"))
    db_session.add_all([old, chosen])
    db_session.commit()
    chosen_hash = chosen.hashed_password
    assert repair_legacy_passwords(db_session) == 1
    assert not verify_password(legacy, old.hashed_password)
    assert chosen.hashed_password == chosen_hash
    assert repair_legacy_passwords(db_session) == 0
