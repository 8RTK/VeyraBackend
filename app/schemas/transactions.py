from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.schemas.fx import Currency

TransactionType = Literal["transfer", "exchange"]


class TransactionQuery(BaseModel):
    type: TransactionType | None = None
    account_id: int | None = Field(default=None, gt=0, le=2147483647)
    currency: Currency | None = None
    from_at: AwareDatetime | None = Field(default=None, description="Inclusive start.")
    to_at: AwareDatetime | None = Field(default=None, description="Exclusive end.")
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1024)


class TransactionItem(BaseModel):
    id: UUID
    type: TransactionType
    created_at: datetime
    description: str | None
    source_account_id: int
    target_account_id: int
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal
    target_amount: Decimal


class TransactionPage(BaseModel):
    items: list[TransactionItem]
    next_cursor: str | None
