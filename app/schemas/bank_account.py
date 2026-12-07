from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    account_id: int = Field(validation_alias="id")
    currency: Literal["PLN", "EUR", "USD"]
    balance: Decimal
    name: str
    is_default: bool
