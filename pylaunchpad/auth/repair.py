import base64
import hashlib
import secrets

from sqlalchemy.orm import Session

from pylaunchpad.auth.security import hash_password, verify_password
from pylaunchpad.models.apikey import APIKey
from pylaunchpad.models.user import User


def repair_legacy_passwords(db: Session) -> int:
    repaired = 0
    last_id = 0
    while True:
        batch = (db.query(User.id, User.email, User.hashed_password)
                 .filter(User.id > last_id).order_by(User.id).limit(100).all())
        if not batch:
            return repaired
        for user_id, email, stored in batch:
            legacy = base64.b64encode(hashlib.sha256(email.encode()).digest()).decode()
            if not verify_password(legacy, stored):
                continue
            changed = db.query(User).filter_by(id=user_id, hashed_password=stored).update(
                {"hashed_password": hash_password(secrets.token_urlsafe(32)), "is_verified": False}
            )
            if changed:
                db.query(APIKey).filter_by(user_id=user_id, is_active=True).update({"is_active": False})
                repaired += 1
        db.commit()
        last_id = batch[-1].id
