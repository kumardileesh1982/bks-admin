import os
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _secret() -> str:
    key = os.getenv("SECRET_KEY")
    if not key:
        if os.getenv("ENVIRONMENT") == "production":
            raise RuntimeError("SECRET_KEY is not set")
        return "dev-secret-change-me-dev-secret-change-me"
    if os.getenv("ENVIRONMENT") == "production" and len(key) < 32:
        raise RuntimeError("SECRET_KEY is too short (use at least 32 characters)")
    return key


def make_token(user_id: int, hours: int = 8) -> str:
    return jwt.encode({"sub": str(user_id), "exp": int(time.time() + hours * 3600)}, _secret(), algorithm="HS256")


def read_token(token: str) -> int | None:
    try:
        return int(jwt.decode(token, _secret(), algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None
