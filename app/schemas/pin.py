from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.schemas.accounts_v2 import AccountName


class PasswordProof(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    password: SecretStr = Field(min_length=1, max_length=128)


class NewPin(PasswordProof):
    pin: SecretStr = Field(min_length=6, max_length=6)

    @field_validator("pin")
    @classmethod
    def six_digits(cls, value: SecretStr) -> SecretStr:
        if any(char not in "0123456789" for char in value.get_secret_value()):
            raise ValueError("PIN must contain six ASCII digits")
        return value


class EnrollDevice(NewPin, AccountName):
    pass


class PinLogin(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    device_id: UUID
    device_secret: SecretStr = Field(min_length=1, max_length=128)
    pin: SecretStr = Field(min_length=1, max_length=128)


class DeviceStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    locked_until: datetime | None
    active: bool


class DeviceSecret(BaseModel):
    device: DeviceStatus
    device_secret: str


class PinStatus(BaseModel):
    devices: list[DeviceStatus]
    account_locked_until: datetime | None
