from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Currency = Literal["PLN", "EUR", "USD"]


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_currency: Currency | None = None
    target_currency: Currency | None = None
    source_account_id: int | None = Field(default=None, gt=0)
    target_account_id: int | None = Field(default=None, gt=0)
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=9, decimal_places=2)

    @model_validator(mode="after")
    def different_currencies(self):
        if (self.source_account_id is None) != (self.target_account_id is None):
            raise ValueError("Provide both account identifiers")
        if self.source_account_id is None and (self.source_currency is None or self.target_currency is None):
            raise ValueError("Provide both accounts or both currencies")
        if self.source_account_id is not None and self.source_account_id == self.target_account_id:
            raise ValueError("Choose different accounts")
        if self.source_currency is not None and self.source_currency == self.target_currency:
            raise ValueError("Choose two different currencies")
        return self


class QuoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source_account_id: int
    target_account_id: int
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal
    target_amount: Decimal
    rate: Decimal
    rate_date: date
    table_number: str
    expires_at: datetime
    fee: Decimal = Decimal("0.00")


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote_id: UUID


class ExchangeResponse(BaseModel):
    id: UUID
    quote: QuoteResponse
    source_balance_after: Decimal
    target_balance_after: Decimal
    created_at: datetime


class RatePoint(BaseModel):
    date: date
    rate: Decimal


class RateHistory(BaseModel):
    base: Currency
    quote: Currency
    source: str = "NBP table A — daily mid rates"
    points: list[RatePoint]


class LatestRates(BaseModel):
    date: date
    table_number: str
    source: str = "NBP table A — daily mid rates"
    rates_in_pln: dict[str, Decimal]
    fetched_at: datetime
