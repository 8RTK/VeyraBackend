from decimal import Decimal

from fastapi import APIRouter

from app.schemas.account import DemoAccountResponse

router = APIRouter(prefix="/demo", tags=["Demo (development only)"])


@router.get("/account", response_model=DemoAccountResponse,
            description="Static virtual account for development. No database access or authentication.")
def demo_account() -> DemoAccountResponse:
    return DemoAccountResponse(account_id=1, currency="PLN", balance=Decimal("15000.00"))
