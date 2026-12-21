from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.demo import DEMO_EMAIL
from app.core.security import decode_access_claims
from app.models import AuthSession, DeviceBinding, User
from app.services.auth_sessions import device_active, utcnow

bearer = HTTPBearer(auto_error=False)


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_auth_settings(request: Request) -> Settings:
    settings = request.app.state.settings
    if settings.jwt_secret is None:
        raise HTTPException(503, "Authentication is not configured")
    return settings


SessionDependency = Annotated[Session, Depends(get_session)]
AuthSettings = Annotated[Settings, Depends(get_auth_settings)]


def current_user(
    session: SessionDependency, settings: AuthSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    unauthorized = HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_access_claims(credentials.credentials, settings)
        user_id = int(claims["sub"])
        session_id = UUID(claims["sid"]) if "sid" in claims else None
        device_id = UUID(claims["device_id"]) if "device_id" in claims else None
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        raise unauthorized from None

    # Access tokens issued before refresh sessions were introduced have no sid.
    statement = select(User).where(User.id == user_id)
    if session_id is not None:
        statement = statement.join(AuthSession, AuthSession.user_id == User.id).where(
            AuthSession.id == session_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utcnow(),
        )
    user = session.scalar(statement)
    if user is None or (user.email == DEMO_EMAIL and settings.app_env != "development"):
        raise unauthorized
    if device_id is not None:
        device = session.get(DeviceBinding, device_id)
        if (device is None or device.user_id != user.id or not device_active(device, user)
                or device.version != claims.get("device_version")):
            raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(current_user)]
