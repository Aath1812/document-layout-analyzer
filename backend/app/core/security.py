"""Password hashing, JWT issuing/validation and role-based access control (spec §11)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import Forbidden, Unauthorized
from app.database.base import User
from app.database.session import get_db

ROLE_RANK = {"VIEWER": 0, "OPERATOR": 1, "ML_ENGINEER": 2, "ADMIN": 3}

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def create_token(user: User) -> tuple[str, int]:
    s = get_settings()
    ttl = s.jwt_ttl_minutes * 60
    now = datetime.now(UTC)
    payload = {"sub": user.id, "email": user.email, "role": user.role, "iat": now, "exp": now + timedelta(seconds=ttl)}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm), ttl


class Principal:
    def __init__(self, user_id: str | None, email: str, role: str) -> None:
        self.user_id = user_id
        self.email = email
        self.role = role

    def has(self, role: str) -> bool:
        return ROLE_RANK.get(self.role, -1) >= ROLE_RANK[role]


ANONYMOUS_ADMIN = Principal(None, "anonymous", "ADMIN")


def current_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    s = get_settings()
    if not s.auth_enabled:
        return ANONYMOUS_ADMIN
    token = creds.credentials if creds else request.query_params.get("access_token")  # <img src> needs a query token
    if not token:
        raise Unauthorized("Missing bearer token")
    try:
        payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.ExpiredSignatureError as e:
        raise Unauthorized("Token expired") from e
    except jwt.PyJWTError as e:
        raise Unauthorized("Invalid token") from e
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise Unauthorized("User no longer exists")
    return Principal(user.id, user.email, user.role)


def require(role: str) -> Callable[..., Principal]:
    def _dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.has(role):
            raise Forbidden(f"Requires role {role} or higher")
        return p

    return _dep


def ensure_bootstrap_admin(db: Session) -> None:
    s = get_settings()
    if db.query(User).count() == 0 and s.bootstrap_admin_email and s.bootstrap_admin_password:
        db.add(
            User(
                email=s.bootstrap_admin_email.lower(),
                password_hash=hash_password(s.bootstrap_admin_password),
                role="ADMIN",
            )
        )
        db.commit()
