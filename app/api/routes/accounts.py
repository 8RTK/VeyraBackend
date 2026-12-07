from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query
from sqlalchemy import select

from app.api.dependencies import CurrentUser, SessionDependency
from app.models import Account, Transfer
from app.repositories.users import find_account
from app.schemas.bank_account import AccountResponse
from app.schemas.accounts_v2 import AccountName, CreateAccount, TransferRequest, TransferResponse
from app.services import accounts as service

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.get("", response_model=list[AccountResponse])
def all_accounts(user: CurrentUser, session: SessionDependency) -> list[AccountResponse]:
    statement = (
        select(Account)
        .where(Account.user_id == user.id)
        .order_by(Account.currency, Account.is_default.desc(), Account.id)
    )
    return [AccountResponse.model_validate(account) for account in session.scalars(statement)]


@router.get("/me", response_model=AccountResponse)
def my_account(user: CurrentUser, session: SessionDependency) -> AccountResponse:
    account = find_account(session, user.id)
    if account is None:
        raise HTTPException(404, "Account not found")
    return AccountResponse.model_validate(account)


@router.post("", response_model=AccountResponse, status_code=201)
def create(data: CreateAccount, user: CurrentUser, session: SessionDependency) -> AccountResponse:
    return AccountResponse.model_validate(service.create_account(session, user.id, data))


@router.patch("/{account_id}", response_model=AccountResponse)
def rename(account_id: int, data: AccountName, user: CurrentUser, session: SessionDependency) -> AccountResponse:
    service.lock_owner(session, user.id)
    account = service.owned_account(session, user.id, account_id)
    account.name = data.name
    session.commit()
    return AccountResponse.model_validate(account)


@router.post("/transfers", response_model=TransferResponse)
def move(data: TransferRequest, user: CurrentUser, session: SessionDependency,
         idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")]) -> TransferResponse:
    return service.transfer(session, user.id, data, idempotency_key)


@router.get("/transfers", response_model=list[TransferResponse])
def history(user: CurrentUser, session: SessionDependency,
            limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)) -> list[TransferResponse]:
    statement = (
        select(Transfer)
        .where(Transfer.user_id == user.id)
        .order_by(Transfer.created_at.desc(), Transfer.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [TransferResponse.model_validate(row) for row in session.scalars(statement)]
