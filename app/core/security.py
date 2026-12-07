from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings

password_hasher = PasswordHash.recommended()
DUMMY_HASH = password_hasher.hash("dummy-password-for-timing-equalization")


def issue_access_token(user_id: int, settings: Settings, *, device_id: UUID | None = None,
                       device_version: int | None = None, session_id: UUID | None = None) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=settings.access_token_minutes),
         "jti": str(uuid4()), "type": "access", "iss": "veyra-backend", "aud": "veyra-api",
         **({"sid": str(session_id)} if session_id else {}),
         **({"device_id": str(device_id), "device_version": device_version} if device_id else {})},
        settings.jwt_secret.get_secret_value(), algorithm="HS256",
    )


def decode_access_claims(token: str, settings: Settings) -> dict:
    payload = jwt.decode(
        token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
        issuer="veyra-backend", audience="veyra-api",
        options={"require": ["sub", "iat", "exp", "jti", "type", "iss", "aud"]},
    )
    if payload["type"] != "access" or not payload["sub"].isdigit():
        raise jwt.InvalidTokenError("Invalid access token")
    user_id = int(payload["sub"])
    if not 0 < user_id <= 2147483647:
        raise jwt.InvalidTokenError("Invalid subject")
    return payload


def decode_access_token(token: str, settings: Settings) -> int:
    return int(decode_access_claims(token, settings)["sub"])
