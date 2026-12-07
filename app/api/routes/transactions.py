from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import AuthSettings, CurrentUser, SessionDependency
from app.schemas.transactions import TransactionPage, TransactionQuery
from app.services.transactions import list_transactions

router = APIRouter(tags=["Transactions"])


@router.get("/transactions", response_model=TransactionPage, responses={
    400: {"description": "invalid_cursor"},
    401: {"description": "Invalid or expired access token"},
    422: {"description": "Invalid query parameters or invalid_date_range"},
    503: {"description": "Authentication is not configured"},
})
def history(query: Annotated[TransactionQuery, Query()], user: CurrentUser,
            session: SessionDependency, settings: AuthSettings) -> TransactionPage:
    """List the user's transfers and executed exchanges using keyset pagination."""
    return list_transactions(session, user.id, query, settings)
