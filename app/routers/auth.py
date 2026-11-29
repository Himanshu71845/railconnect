import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import get_settings
from app.database import get_session
from app.deps import get_current_user, get_token_payload
from app.email_dev import send_email
from app.models import PasswordResetToken, RevokedToken, User
from app.schemas import (
    ForgotPasswordRequest,
    MessageOut,
    ResetPasswordRequest,
    Token,
    UserCreate,
    UserRead,
)
from app.security import (
    create_access_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.timeutils import utcnow

router = APIRouter(prefix="/auth", tags=["Accounts"])

_DUMMY_HASH = hash_password("dummy-password-1")  # equalises timing for unknown emails


@router.post("/register", response_model=UserRead, status_code=201)
def register(data: UserCreate, session: Session = Depends(get_session)):
    if session.exec(select(User).where(User.email == data.email)).first():
        raise HTTPException(409, "An account with this email already exists")
    user = User(name=data.name, email=data.email, hashed_password=hash_password(data.password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "An account with this email already exists")
    session.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], session: Session = Depends(get_session)):
    """Use your e-mail address in the `username` field."""
    user = session.exec(select(User).where(User.email == form.username.strip().lower())).first()
    valid = verify_password(form.password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not valid:
        raise HTTPException(401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})
    if not user.is_active:
        raise HTTPException(403, "Account is deactivated")
    token, lifetime = create_access_token(user)
    return Token(access_token=token, expires_in=lifetime)


@router.post("/logout", response_model=MessageOut)
def logout(
    payload: dict = Depends(get_token_payload),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Server-side logout: the token's unique id (jti) goes on a denylist until it would expire."""
    expires_at = datetime.fromtimestamp(payload["exp"], timezone.utc).replace(tzinfo=None)
    session.exec(delete(RevokedToken).where(RevokedToken.expires_at < utcnow()))  # tidy up
    session.add(RevokedToken(jti=payload["jti"], expires_at=expires_at))
    session.commit()
    return MessageOut(message="Logged out. This token can no longer be used.")


@router.post("/forgot-password", response_model=MessageOut)
def forgot_password(data: ForgotPasswordRequest, session: Session = Depends(get_session)):
    """Always answers the same way so the endpoint cannot be used to discover registered emails."""
    settings = get_settings()
    user = session.exec(select(User).where(User.email == data.email.lower())).first()
    if user is not None and user.is_active:
        raw_token = secrets.token_urlsafe(32)
        session.exec(  # older unused tokens stop working
            update(PasswordResetToken)
            .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used == False)  # noqa: E712
            .values(used=True)
            .execution_options(synchronize_session=False)
        )
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(raw_token),  # only the hash is stored
                expires_at=utcnow() + timedelta(minutes=settings.reset_token_expire_minutes),
            )
        )
        session.commit()
        send_email(
            to=user.email,
            subject="RailConnect password reset",
            body=(
                f"Use this token with POST /auth/reset-password within "
                f"{settings.reset_token_expire_minutes} minutes. It works only once.\n\n{raw_token}"
            ),
        )
    return MessageOut(message="If an account exists for that email, a password reset token has been sent.")


@router.post("/reset-password", response_model=MessageOut)
def reset_password(data: ResetPasswordRequest, session: Session = Depends(get_session)):
    token_hash = hash_token(data.token)
    # Consume the token atomically: only one request can flip used False -> True.
    result = session.exec(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used == False,  # noqa: E712
            PasswordResetToken.expires_at > utcnow(),
        )
        .values(used=True)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        session.rollback()
        raise HTTPException(400, "Reset token is invalid, expired or has already been used")
    record = session.exec(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)).one()
    user = session.get(User, record.user_id)
    user.hashed_password = hash_password(data.new_password)
    user.token_version += 1  # every JWT issued before the reset stops working
    session.add(user)
    session.commit()
    return MessageOut(message="Password updated. Please log in with your new password.")
