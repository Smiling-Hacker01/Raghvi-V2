import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db_session
from app.middleware.auth import get_current_user
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.security.jwt import (
    REFRESH_TOKEN_TYPE,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_token,
    refresh_token_expires_at,
)
from app.security.password import hash_password, verify_password
from app.services.email import send_email

router = APIRouter(prefix="/auth", tags=["auth"])
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]

# Password-reset tuning: a short numeric code emailed to the user, valid briefly,
# with a hard cap on guesses to make brute force of the 6-digit space infeasible.
RESET_CODE_TTL_MINUTES = 15
RESET_CODE_MAX_ATTEMPTS = 5
_GENERIC_RESET_RESPONSE = {
    "message": "If an account exists for that email, a reset code has been sent."
}


class AuthTokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class SignupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=256)
    name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    preferences: dict = Field(default_factory=dict)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("email must be valid")
        return value.strip().lower()

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.strip().lower()


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class UserProfile(BaseModel):
    id: str
    username: str
    email: str
    name: str | None
    phone: str | None
    preferences: dict


class UpdateProfileRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    # The phone's IANA timezone (e.g. "Asia/Kolkata"); meetings are read and booked in it.
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "@" not in value:
            raise ValueError("email must be valid")
        return value.strip().lower()

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value.strip())
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise ValueError("timezone must be an IANA name such as Asia/Kolkata") from err
        return value.strip()


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class ResetPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    code: str = Field(min_length=4, max_length=12)
    new_password: str = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


async def _revoke_all_refresh_tokens(session: AsyncSession, user_id: str) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC).replace(tzinfo=None))
    )


async def _issue_tokens(session: AsyncSession, user_id: str) -> AuthTokens:
    access_token = create_access_token(user_id)
    refresh_token = create_refresh_token(user_id)
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_token(refresh_token),
            expires_at=refresh_token_expires_at(),
        )
    )
    await session.commit()
    return AuthTokens(access_token=access_token, refresh_token=refresh_token)


def _in_reuse_grace(token_record: RefreshToken) -> bool:
    """True if refresh rotated this token moments ago. The phone may never have received
    the replacement (the response was lost), so it may present this one once more."""
    rotated_at = token_record.rotated_at
    if rotated_at is None:
        return False  # revoked by logout or revoke-all: never reusable
    if rotated_at.tzinfo is None:
        rotated_at = rotated_at.replace(tzinfo=UTC)
    grace = timedelta(seconds=get_settings().refresh_token_reuse_grace_seconds)
    return datetime.now(UTC) - rotated_at <= grace


async def _get_valid_refresh_token(
    session: AsyncSession, token: str, allow_rotated: bool = False
) -> RefreshToken:
    payload = decode_token(token, REFRESH_TOKEN_TYPE)
    token_record = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token))
    )
    if token_record is None or token_record.user_id != payload.get("user_id"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    if token_record.revoked_at is not None and not (
        allow_rotated and _in_reuse_grace(token_record)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
    expires_at = token_record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    return token_record


@router.post("/register", response_model=AuthTokens, status_code=status.HTTP_201_CREATED)
@router.post("/signup", response_model=AuthTokens, status_code=status.HTTP_201_CREATED)
async def signup(request: SignupRequest, session: DbSession) -> AuthTokens:
    user = User(
        username=request.username,
        email=request.email,
        password_hash=hash_password(request.password),
        name=request.name,
        phone=request.phone,
        preferences=request.preferences,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Username or email already exists"
        ) from exc
    return await _issue_tokens(session, user.id)


@router.post("/login", response_model=AuthTokens)
async def login(request: LoginRequest, session: DbSession) -> AuthTokens:
    username_or_email = request.username.strip().lower()
    user = await session.scalar(
        select(User).where(or_(User.username == username_or_email, User.email == username_or_email))
    )
    if user is None or not verify_password(request.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    return await _issue_tokens(session, user.id)


@router.post("/refresh", response_model=AuthTokens)
async def refresh(request: RefreshRequest, session: DbSession) -> AuthTokens:
    token_record = await _get_valid_refresh_token(
        session, request.refresh_token, allow_rotated=True
    )
    if token_record.revoked_at is None:
        now = datetime.now(UTC).replace(tzinfo=None)
        token_record.revoked_at = now
        token_record.rotated_at = now
    return await _issue_tokens(session, token_record.user_id)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: LogoutRequest, session: DbSession) -> None:
    token_record = await _get_valid_refresh_token(session, request.refresh_token)
    token_record.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    await session.commit()


@router.post("/revoke-all", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_all(
    current_user: CurrentUser,
    session: DbSession,
) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == current_user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC).replace(tzinfo=None))
    )
    await session.commit()


@router.get("/me", response_model=UserProfile)
async def me(current_user: CurrentUser) -> UserProfile:
    return UserProfile(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        name=current_user.name,
        phone=current_user.phone,
        preferences=current_user.preferences,
    )


@router.patch("/me", response_model=UserProfile)
async def update_me(
    request: UpdateProfileRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> UserProfile:
    if request.name is not None:
        current_user.name = request.name.strip() or None
    if request.phone is not None:
        current_user.phone = request.phone.strip() or None
    if request.email is not None and request.email != current_user.email:
        current_user.email = request.email
    if request.timezone is not None:
        # Reassign so the JSON column is seen as changed.
        current_user.preferences = {
            **(current_user.preferences or {}),
            "timezone": request.timezone,
        }
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That email is already in use"
        ) from exc
    await session.commit()
    return UserProfile(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        name=current_user.name,
        phone=current_user.phone,
        preferences=current_user.preferences,
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    request: ChangePasswordRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> None:
    if not verify_password(request.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect"
        )
    current_user.password_hash = hash_password(request.new_password)
    # Force other sessions to re-authenticate with the new password.
    await _revoke_all_refresh_tokens(session, current_user.id)
    await session.commit()


@router.post("/forgot-password")
async def forgot_password(
    request: ForgotPasswordRequest,
    session: DbSession,
    background_tasks: BackgroundTasks,
) -> dict[str, str]:
    """Begin a password reset. Always responds identically (and immediately) to avoid
    leaking which emails are registered; the email is sent in the background so a slow
    mail provider never blocks the response."""
    user = await session.scalar(select(User).where(User.email == request.email))
    if user is not None:
        # Invalidate any outstanding codes, then issue a fresh one.
        await session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=datetime.now(UTC).replace(tzinfo=None))
        )
        code = f"{secrets.randbelow(1_000_000):06d}"
        session.add(
            PasswordResetToken(
                user_id=user.id,
                code_hash=hash_token(code),
                expires_at=datetime.now(UTC) + timedelta(minutes=RESET_CODE_TTL_MINUTES),
            )
        )
        await session.commit()
        background_tasks.add_task(
            send_email,
            user.email,
            "Your Raghvi password reset code",
            (
                f"Hi{(' ' + user.name) if user.name else ''},\n\n"
                f"Your Raghvi password reset code is: {code}\n\n"
                f"It expires in {RESET_CODE_TTL_MINUTES} minutes. Enter it in the app to set a "
                "new password.\n\nIf you didn't request this, you can safely ignore this email."
            ),
        )
    return _GENERIC_RESET_RESPONSE


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(request: ResetPasswordRequest, session: DbSession) -> None:
    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="That code is invalid or has expired. Please request a new one.",
    )
    user = await session.scalar(select(User).where(User.email == request.email))
    if user is None:
        raise invalid

    token = await session.scalar(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .order_by(PasswordResetToken.created_at.desc())
    )
    if token is None:
        raise invalid

    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise invalid

    if token.attempts >= RESET_CODE_MAX_ATTEMPTS:
        token.used_at = datetime.now(UTC).replace(tzinfo=None)
        await session.commit()
        raise invalid

    token.attempts += 1
    if not secrets.compare_digest(token.code_hash, hash_token(request.code)):
        await session.commit()
        raise invalid

    user.password_hash = hash_password(request.new_password)
    token.used_at = datetime.now(UTC).replace(tzinfo=None)
    await _revoke_all_refresh_tokens(session, user.id)
    await session.commit()
