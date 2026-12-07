from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class DemoAccountResponse(BaseModel):
    account_id: int
    currency: Literal["PLN"]
    balance: Decimal = Field(max_digits=18, decimal_places=2)
