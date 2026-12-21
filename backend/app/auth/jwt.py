import bcrypt
import jwt
from datetime import datetime, timedelta, timezone
from app.config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + timedelta(minutes = settings.jwt_expire_minutes),
    }

    return jwt.encode(payload, settings.jwt_secret, algorithm = settings.jwt_algorithm)


def decode_access_token(token: str) -> str | None:
    settings = get_settings()

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms = [settings.jwt_algorithm])
        return payload.get("sub")
    except jwt.PyJWTError:
        return None
