"""Password hashing, JWT tokens and the role-checking dependencies."""
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import User
from app.db.session import get_db

ALGORITHM = "HS256"
_pwd = CryptContext(schemes=["bcrypt"])
_bearer = HTTPBearer(auto_error=False)
_SESSION_EXPIRED = HTTPException(401, "Your session has expired. Sign in again.")


def hash_password(password: str) -> str:
    """Return a bcrypt hash of the password."""
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against its stored hash."""
    return _pwd.verify(password, password_hash)


def create_access_token(user_id: uuid.UUID) -> str:
    """Create a signed JWT that expires after ACCESS_TOKEN_MINUTES."""
    settings = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": str(user_id), "exp": expires}, settings.jwt_secret, ALGORITHM)


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """Return the signed-in user, or raise 401."""
    if creds is None:
        raise HTTPException(401, "You are not signed in. Sign in to continue.")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, [ALGORITHM])
        user = db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _SESSION_EXPIRED from None
    if user is None:
        raise _SESSION_EXPIRED
    return user


def require_role(*roles: str) -> Callable[[User], User]:
    """Build a dependency that allows only the given roles."""

    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            allowed = " or ".join(roles)
            raise HTTPException(
                403, f"This page is for {allowed} accounts. Sign in with one to continue."
            )
        return user

    return check
