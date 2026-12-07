import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.demo import DEMO_EMAIL
from app.core.errors import DomainError
from app.core.security import issue_access_token
from app.models import AuthSession, DeviceBinding, User
from app.schemas.auth import TokenResponse

SESSION_LIFETIME = timedelta(days=30)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def device_active(device: DeviceBinding, user: User) -> bool:
    return (device.revoked_at is None and device.expires_at > utcnow()
            and hmac.compare_digest(device.password_fingerprint, digest(user.password_hash)))


def issue(auth_session: AuthSession, settings: Settings, now: datetime) -> TokenResponse:
    refresh = f"{auth_session.id}.{secrets.token_urlsafe(32)}"
    auth_session.refresh_hash = digest(refresh)
    return TokenResponse(
        access_token=issue_access_token(
            auth_session.user_id, settings, session_id=auth_session.id,
            device_id=auth_session.device_id, device_version=auth_session.device_version,
        ),
        expires_in=settings.access_token_minutes * 60,
        refresh_token=refresh,
        refresh_expires_in=max(1, int((auth_session.expires_at - now).total_seconds())),
    )


def create(session: Session, user: User, settings: Settings,
           device: DeviceBinding | None = None) -> TokenResponse:
    now = utcnow()
    expires_at = now + SESSION_LIFETIME
    if device is not None:
        expires_at = min(expires_at, device.expires_at)
    row = AuthSession(
        id=uuid4(), user_id=user.id, expires_at=expires_at,
        device_id=device.id if device else None, device_version=device.version if device else None,
    )
    response = issue(row, settings, now)
    session.add(row)
    session.commit()
    return response


def find_locked(session: Session, token: str, *, lock_owner: bool) -> AuthSession | None:
    try:
        session_id = UUID(token.split(".", 1)[0])
    except ValueError:
        return None
    token_hash = digest(token)
    # Reject unknown tokens before acquiring locks. Recheck after locking for concurrent rotation.
    owner_id = session.scalar(select(AuthSession.user_id).where(
        AuthSession.id == session_id, AuthSession.refresh_hash == token_hash,
        AuthSession.revoked_at.is_(None),
    ))
    if owner_id is None:
        return None
    if lock_owner:
        # PIN mutations also acquire the owner before modifying device sessions.
        session.execute(select(User.id).where(User.id == owner_id).with_for_update()).scalar_one()
    row = session.scalar(select(AuthSession).where(AuthSession.id == session_id).with_for_update())
    if row is None or row.revoked_at is not None or not hmac.compare_digest(row.refresh_hash, token_hash):
        return None
    return row


def refresh(session: Session, token: str, settings: Settings) -> TokenResponse:
    row = find_locked(session, token, lock_owner=True)
    now = utcnow()
    invalid = DomainError(401, "invalid_refresh_token")
    if row is None or row.expires_at <= now:
        raise invalid
    user = session.get(User, row.user_id)
    if user is None or (user.email == DEMO_EMAIL and settings.app_env != "development"):
        raise invalid
    if row.device_id is not None:
        device = session.get(DeviceBinding, row.device_id)
        if (device is None or device.user_id != user.id or device.version != row.device_version
                or not device_active(device, user)):
            raise invalid
    response = issue(row, settings, now)
    session.commit()
    return response


def logout(session: Session, token: str) -> None:
    row = find_locked(session, token, lock_owner=False)
    if row is not None:
        row.revoked_at = utcnow()
        session.commit()


def revoke_devices(session: Session, user_id: int, device_id: UUID | None = None) -> None:
    statement = update(AuthSession).where(
        AuthSession.user_id == user_id, AuthSession.device_id.is_not(None),
        AuthSession.revoked_at.is_(None),
    )
    if device_id is not None:
        statement = statement.where(AuthSession.device_id == device_id)
    session.execute(statement.values(revoked_at=utcnow()))
