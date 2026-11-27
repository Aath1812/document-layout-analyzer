from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, Unauthorized
from app.core.security import Principal, create_token, current_principal, hash_password, require, verify_password
from app.database.base import User
from app.database.session import get_db
from app.schemas.api import LoginRequest, TokenResponse, UserCreate, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.query(User).filter(User.email == body.email.lower().strip()).one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise Unauthorized("Invalid email or password")
    token, ttl = create_token(user)
    return TokenResponse(access_token=token, expires_in=ttl, user=UserOut(id=user.id, email=user.email, role=user.role))


@router.get("/me", response_model=UserOut)
def me(p: Principal = Depends(current_principal)) -> UserOut:
    return UserOut(id=p.user_id, email=p.email, role=p.role)


@router.get("/users", response_model=list[UserOut])
def list_users(_: Principal = Depends(require("ADMIN")), db: Session = Depends(get_db)) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in db.query(User).order_by(User.created_at).all()]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, _: Principal = Depends(require("ADMIN")), db: Session = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    if db.query(User).filter(User.email == email).first():
        raise ConflictError("User already exists")
    u = User(email=email, password_hash=hash_password(body.password), role=body.role)
    db.add(u)
    db.commit()
    return UserOut.model_validate(u)
