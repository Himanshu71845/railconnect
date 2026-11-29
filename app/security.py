import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import jwt
from jose.exceptions import ExpiredSignatureError, JWTError

from app.config import get_settings
from app.models import User


class TokenError(Exception):
    """Raised when a JWT is missing claims, malformed, tampered with or expired."""


def hash_password(password: str) -> str:
    rounds = get_settings().bcrypt_rounds
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:  # malformed hash or >72-byte password
        return False


def hash_token(raw_token: str) -> str:
    """Reset tokens are stored hashed, like passwords (but SHA-256 is fine: they are random)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(user: User) -> tuple[str, int]:
    """Returns (jwt, lifetime in seconds)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    lifetime = timedelta(minutes=settings.access_token_expire_minutes)
    claims = {
        "sub": str(user.id),
        "jti": uuid.uuid4().hex,  # unique id, used for logout / revocation
        "tv": user.token_version,  # invalidated when the password is reset
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
    }
    token = jwt.encode(claims, settings.secret_key, algorithm=settings.algorithm)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except ExpiredSignatureError as exc:
        raise TokenError("Token has expired") from exc
    except JWTError as exc:
        raise TokenError("Invalid token") from exc
    if not all(key in payload for key in ("sub", "jti", "tv", "exp")):
        raise TokenError("Invalid token")
    return payload
