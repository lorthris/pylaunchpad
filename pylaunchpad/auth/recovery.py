import hmac
import logging
import smtplib
import ssl
import time
from email.message import EmailMessage

from sqlalchemy.orm import Session

from pylaunchpad.auth.security import hash_password
from pylaunchpad.config import settings
from pylaunchpad.database import insert_or_existing
from pylaunchpad.models.apikey import APIKey
from pylaunchpad.models.user import RecoveryRequest, User

LINK_LIFETIME_SECONDS = 1800
RESEND_SECONDS = 60
logger = logging.getLogger(__name__)


def _signature(user: User, expires: int) -> str:
    message = f"reset:{user.id}:{expires}:{user.email}:{user.hashed_password}"
    return hmac.digest(settings.SECRET_KEY.encode(), message.encode(), "sha256").hex()


def reserve_link(user: User, db: Session) -> str | None:
    now = int(time.time())
    lookup = db.query(RecoveryRequest).filter_by(id=user.id)
    previous = lookup.first()
    if previous is None:
        request = RecoveryRequest(id=user.id, sent_at=now)
        previous = insert_or_existing(db, request, lookup)
        if previous is request:
            previous = None
    if previous is not None:
        changed = lookup.filter(RecoveryRequest.sent_at <= now - RESEND_SECONDS).update({"sent_at": now})
        db.commit()
        if not changed:
            return None
    expires = now + LINK_LIFETIME_SECONDS
    token = f"{user.id}.{expires}.{_signature(user, expires)}"
    return f"{str(settings.RECOVERY_BASE_URL).rstrip('/')}/reset-password#{token}"


def send_link(email: str, link: str) -> None:
    message = EmailMessage()
    message["From"] = str(settings.SMTP_FROM)
    message["To"] = email
    message["Subject"] = "Set your PyLaunchpad password"
    message.set_content(f"Use this link within 30 minutes to set your password:\n\n{link}\n")
    try:
        with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10,
                              context=ssl.create_default_context()) as smtp:
            if settings.SMTP_USERNAME:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD.get_secret_value())
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("Password recovery email failed (%s). Check the SMTP configuration.", type(exc).__name__)


def set_password(db: Session, token: str, password: str) -> bool:
    parts = token.split(".")
    if len(parts) != 3 or not token.isascii():
        return False
    try:
        user_id, expires = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    if not 0 < user_id < 2**63 or expires <= time.time():
        return False
    user = db.get(User, user_id)
    if not user or not user.is_active or not hmac.compare_digest(parts[2], _signature(user, expires)):
        return False
    # Only the first concurrent request can change the password used to sign this link.
    changed = db.query(User).filter_by(id=user_id, email=user.email, hashed_password=user.hashed_password,
                                       is_active=True).update({"hashed_password": hash_password(password),
                                                               "is_verified": True})
    if changed:
        db.query(APIKey).filter_by(user_id=user_id, is_active=True).update({"is_active": False})
    db.commit()
    return bool(changed)
