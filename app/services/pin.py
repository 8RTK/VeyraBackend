import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.demo import DEMO_EMAIL
from app.core.errors import DomainError
from app.core.security import password_hasher
from app.models import AuthGuard, DeviceBinding, User
from app.schemas.auth import TokenResponse
from app.schemas.pin import DeviceSecret, DeviceStatus, PinStatus
from app.services import auth_sessions
from app.services.auth_sessions import device_active as active, digest

LOCK_TIME = timedelta(minutes=15)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def locked_user(session: Session, user_id: int) -> User:
    return session.scalars(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True)).one()


def guard(session: Session, key: str) -> AuthGuard:
    session.execute(insert(AuthGuard).values(key=key, failures=0, window_start=utcnow())
                    .on_conflict_do_nothing(index_elements=["key"]))
    return session.scalars(select(AuthGuard).where(AuthGuard.key == key).with_for_update()
                           .execution_options(populate_existing=True)).one()


def global_budget(session: Session) -> None:
    state = guard(session, "pin:global")
    now = utcnow()
    if now - state.window_start >= timedelta(minutes=1):
        state.window_start, state.failures = now, 0
    if state.failures >= 120:
        session.commit()
        raise DomainError(429, "pin_rate_limited")
    state.failures += 1
    session.commit()


def blocked(state: AuthGuard | DeviceBinding, now: datetime) -> bool:
    if state.locked_until and state.locked_until > now:
        return True
    if state.locked_until:
        state.locked_until, state.failures = None, 0
    return False


def fail(state: AuthGuard | DeviceBinding, limit: int, now: datetime) -> None:
    state.failures += 1
    if state.failures >= limit:
        state.locked_until = now + LOCK_TIME


def verify_password(session: Session, user: User, password: str) -> None:
    state = guard(session, f"reauth:{user.id}")
    now = utcnow()
    if blocked(state, now):
        session.commit()
        raise DomainError(401, "password_reauthentication_failed")
    if not password_hasher.verify(password, user.password_hash):
        fail(state, 5, now)
        session.commit()
        raise DomainError(401, "password_reauthentication_failed")
    state.failures, state.locked_until = 0, None


def status(device: DeviceBinding, user: User) -> DeviceStatus:
    return DeviceStatus(id=device.id, name=device.name, created_at=device.created_at,
                        expires_at=device.expires_at, revoked_at=device.revoked_at,
                        locked_until=device.locked_until, active=active(device, user))


def enroll(session: Session, user_id: int, name: str, password: str, pin: str) -> DeviceSecret:
    user = locked_user(session, user_id)
    verify_password(session, user, password)
    count = session.scalar(select(func.count()).select_from(DeviceBinding).where(
        DeviceBinding.user_id == user_id, DeviceBinding.revoked_at.is_(None),
        DeviceBinding.expires_at > utcnow(), DeviceBinding.password_fingerprint == digest(user.password_hash)))
    if count >= 5:
        raise DomainError(409, "device_limit_reached")
    secret = secrets.token_urlsafe(32)
    device = DeviceBinding(user_id=user_id, name=name, secret_hash=digest(secret),
                           pin_hash=password_hasher.hash(pin), password_fingerprint=digest(user.password_hash),
                           expires_at=utcnow() + timedelta(days=90))
    session.add(device)
    session.flush()
    response = DeviceSecret(device=status(device, user), device_secret=secret)
    session.commit()
    return response


def login(session: Session, device_id: UUID, secret: str, pin: str, settings: Settings) -> TokenResponse:
    owner_id = session.scalar(select(DeviceBinding.user_id).where(DeviceBinding.id == device_id))
    if owner_id is None:
        session.rollback()
        raise DomainError(401, "pin_authentication_failed")
    user = locked_user(session, owner_id)
    device = session.scalars(select(DeviceBinding).where(DeviceBinding.id == device_id).with_for_update()
                             .execution_options(populate_existing=True)).one()
    state = guard(session, f"pin:{user.id}")
    now = utcnow()
    if not active(device, user) or (user.email == DEMO_EMAIL and settings.app_env != "development"):
        session.rollback()
        raise DomainError(401, "pin_authentication_failed")
    if blocked(state, now) or blocked(device, now):
        session.commit()
        raise DomainError(401, "pin_authentication_failed")
    valid_secret = hmac.compare_digest(device.secret_hash, digest(secret))
    valid_pin = password_hasher.verify(pin, device.pin_hash) if valid_secret else False
    if not (valid_secret and valid_pin):
        fail(state, 10, now)
        fail(device, 5, now)
        session.commit()
        raise DomainError(401, "pin_authentication_failed")
    device.failures = state.failures = 0
    device.locked_until = state.locked_until = None
    return auth_sessions.create(session, user, settings, device)


def own_device(session: Session, user_id: int, device_id: UUID) -> DeviceBinding:
    device = session.scalar(select(DeviceBinding).where(DeviceBinding.id == device_id,
                            DeviceBinding.user_id == user_id).with_for_update()
                            .execution_options(populate_existing=True))
    if device is None:
        raise DomainError(404, "device_not_found")
    return device


def change_pin(session: Session, user_id: int, device_id: UUID, password: str, pin: str) -> DeviceSecret:
    user = locked_user(session, user_id)
    verify_password(session, user, password)
    device = own_device(session, user_id, device_id)
    if not active(device, user):
        raise DomainError(409, "device_inactive")
    secret = secrets.token_urlsafe(32)
    device.secret_hash, device.pin_hash = digest(secret), password_hasher.hash(pin)
    device.version += 1
    auth_sessions.revoke_devices(session, user_id, device.id)
    device.failures, device.locked_until = 0, None
    state = guard(session, f"pin:{user_id}")
    state.failures, state.locked_until = 0, None
    response = DeviceSecret(device=status(device, user), device_secret=secret)
    session.commit()
    return response


def revoke(session: Session, user_id: int, device_id: UUID) -> None:
    locked_user(session, user_id)
    device = own_device(session, user_id, device_id)
    if device.revoked_at is None:
        device.revoked_at = utcnow()
        device.version += 1
    auth_sessions.revoke_devices(session, user_id, device.id)
    session.commit()


def reset(session: Session, user_id: int, password: str) -> None:
    user = locked_user(session, user_id)
    verify_password(session, user, password)
    for device in session.scalars(select(DeviceBinding).where(DeviceBinding.user_id == user_id).with_for_update()):
        device.revoked_at = utcnow()
        device.version += 1
        device.failures, device.locked_until = 0, None
    auth_sessions.revoke_devices(session, user_id)
    state = guard(session, f"pin:{user_id}")
    state.failures, state.locked_until = 0, None
    session.commit()


def list_status(session: Session, user: User) -> PinStatus:
    state = session.get(AuthGuard, f"pin:{user.id}")
    devices = session.scalars(select(DeviceBinding).where(DeviceBinding.user_id == user.id)
                              .order_by(DeviceBinding.created_at, DeviceBinding.id))
    return PinStatus(devices=[status(device, user) for device in devices],
                     account_locked_until=state.locked_until if state else None)
