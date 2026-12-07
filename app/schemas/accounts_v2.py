import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from app.schemas.fx import Currency


def money_text(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError("Amount must be decimal text with at most two fractional digits")
    return value


MoneyInput = Annotated[Decimal, BeforeValidator(money_text), Field(gt=0, le=Decimal("1000000"))]


class AccountName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("Name must be nonempty and contain no control characters")
        return value


class CreateAccount(AccountName):
    currency: Currency


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_account_id: int = Field(gt=0)
    target_account_id: int = Field(gt=0)
    amount: MoneyInput
    description: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_accounts(self):
        if self.source_account_id == self.target_account_id:
            raise ValueError("Choose different accounts")
        return self


class TransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source_account_id: int
    target_account_id: int
    currency: Currency
    amount: Decimal
    description: str | None
    source_balance_after: Decimal
    target_balance_after: Decimal
    created_at: datetime
