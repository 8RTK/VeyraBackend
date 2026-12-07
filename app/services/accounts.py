from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.models import Account, User, Transfer
from app.schemas.accounts_v2 import CreateAccount, TransferRequest, TransferResponse

ACCOUNT_LIMIT = 20
BALANCE_LIMIT = Decimal("9999999999999999.99")


def lock_owner(session: Session, user_id: int) -> None:
    session.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()


def owned_account(session: Session, user_id: int, account_id: int) -> Account:
    account = session.scalar(select(Account).where(Account.user_id == user_id, Account.id == account_id))
    if account is None:
        raise DomainError(404, "account_not_found")
    return account


def ensure_capacity(session: Session, user_id: int) -> None:
    if session.scalar(select(func.count()).select_from(Account).where(Account.user_id == user_id)) >= ACCOUNT_LIMIT:
        raise DomainError(409, "account_limit_reached")


def default_account(session: Session, user_id: int, currency: str) -> Account:
    """Caller holds the owner lock. Creates only an absent default with zero balance."""
    account = session.scalar(select(Account).where(Account.user_id == user_id, Account.currency == currency,
                                                  Account.is_default.is_(True)))
    if account is None:
        ensure_capacity(session, user_id)
        account = Account(user_id=user_id, currency=currency, name=f"Główny {currency}",
                          balance=Decimal("0.00"), is_default=True)
        session.add(account)
        session.flush()
    return account


def create_account(session: Session, user_id: int, data: CreateAccount) -> Account:
    lock_owner(session, user_id)
    ensure_capacity(session, user_id)
    exists = session.scalar(select(Account.id).where(Account.user_id == user_id,
                            Account.currency == data.currency, Account.is_default.is_(True)))
    account = Account(user_id=user_id, currency=data.currency, name=data.name,
                      balance=Decimal("0.00"), is_default=exists is None)
    session.add(account)
    session.commit()
    return account


def transfer(session: Session, user_id: int, data: TransferRequest, key: UUID) -> TransferResponse:
    try:
        lock_owner(session, user_id)
        previous = session.scalar(select(Transfer).where(Transfer.user_id == user_id, Transfer.idempotency_key == key))
        if previous:
            if any(getattr(previous, field) != getattr(data, field) for field in
                   ("source_account_id", "target_account_id", "amount", "description")):
                raise DomainError(409, "idempotency_key_reused")
            result = TransferResponse.model_validate(previous)
            session.commit()
            return result
        rows = session.scalars(select(Account).where(Account.user_id == user_id,
                               Account.id.in_([data.source_account_id, data.target_account_id]))
                               .order_by(Account.id).with_for_update().execution_options(populate_existing=True)).all()
        if len(rows) != 2:
            raise DomainError(404, "account_not_found")
        by_id = {account.id: account for account in rows}
        source, target = by_id[data.source_account_id], by_id[data.target_account_id]
        if source.currency != target.currency:
            raise DomainError(422, "currency_mismatch")
        if source.balance < data.amount:
            raise DomainError(409, "insufficient_funds")
        if target.balance + data.amount > BALANCE_LIMIT:
            raise DomainError(409, "balance_limit_exceeded")
        source.balance -= data.amount
        target.balance += data.amount
        operation = Transfer(user_id=user_id, idempotency_key=key, currency=source.currency,
                             **data.model_dump(), source_balance_after=source.balance,
                             target_balance_after=target.balance)
        session.add(operation)
        session.flush()
        result = TransferResponse.model_validate(operation)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
