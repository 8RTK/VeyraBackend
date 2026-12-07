from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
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
    except jwt.InvalidTokenError:
        raise unauthorized from None
    user = session.get(User, user_id)
    if user is None or (user.email == DEMO_EMAIL and settings.app_env != "development"):
        raise unauthorized
    if "sid" in claims:
        try:
            auth_session = session.get(AuthSession, UUID(claims["sid"]))
        except (ValueError, TypeError, AttributeError):
            raise unauthorized from None
        if (auth_session is None or auth_session.user_id != user.id
                or auth_session.revoked_at is not None or auth_session.expires_at <= utcnow()):
            raise unauthorized
    if "device_id" in claims:
        try:
            device = session.get(DeviceBinding, UUID(claims["device_id"]))
        except (ValueError, TypeError, AttributeError):
            raise unauthorized from None
        if (device is None or device.user_id != user.id or not device_active(device, user)
                or device.version != claims.get("device_version")):
            raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(current_user)]
