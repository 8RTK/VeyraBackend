from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.models import Account
from app.models.fx import Exchange, ExchangeQuote
from app.schemas.fx import ExchangeResponse, QuoteRequest, QuoteResponse
from app.services.accounts import BALANCE_LIMIT, default_account, lock_owner
from app.services.rates import NbpProvider, cross_rate


class ExchangeError(DomainError):
    pass


def create_quote(session: Session, user_id: int, data: QuoteRequest, provider: NbpProvider) -> ExchangeQuote:
    rates = provider.latest()
    lock_owner(session, user_id)
    if data.source_account_id is not None:
        statement = select(Account).where(
            Account.user_id == user_id,
            Account.id.in_([data.source_account_id, data.target_account_id]),
        )
        accounts = {account.id: account for account in session.scalars(statement)}
        if len(accounts) != 2:
            raise ExchangeError(404, "account_not_found")
        source = accounts[data.source_account_id]
        target_account = accounts[data.target_account_id]
        if ((data.source_currency and data.source_currency != source.currency) or
                (data.target_currency and data.target_currency != target_account.currency)):
            raise ExchangeError(422, "currency_mismatch")
    else:
        source = default_account(session, user_id, data.source_currency)
        target_account = default_account(session, user_id, data.target_currency)
    if source.currency == target_account.currency:
        raise ExchangeError(422, "currency_mismatch")
    rate = cross_rate(rates.rates_in_pln, source.currency, target_account.currency)
    target = (data.amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    if target <= 0:
        raise ExchangeError(422, "amount_too_small")
    quote = ExchangeQuote(user_id=user_id, source_currency=source.currency,
                          target_currency=target_account.currency, source_amount=data.amount,
                          source_account_id=source.id, target_account_id=target_account.id,
                          target_amount=target, rate=rate, rate_date=rates.date,
                          table_number=rates.table_number,
                          expires_at=datetime.now(timezone.utc) + timedelta(seconds=60))
    session.add(quote)
    session.commit()
    return quote


def result(exchange: Exchange, quote: ExchangeQuote) -> ExchangeResponse:
    return ExchangeResponse(id=exchange.id, quote=QuoteResponse.model_validate(quote),
                            source_balance_after=exchange.source_balance_after,
                            target_balance_after=exchange.target_balance_after,
                            created_at=exchange.created_at)


def list_exchanges(session: Session, user_id: int, limit: int, offset: int) -> list[ExchangeResponse]:
    statement = (
        select(Exchange, ExchangeQuote)
        .join(ExchangeQuote, Exchange.quote_id == ExchangeQuote.id)
        .where(Exchange.user_id == user_id)
        .order_by(Exchange.created_at.desc(), Exchange.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [result(exchange, quote) for exchange, quote in session.execute(statement)]


def confirm(session: Session, user_id: int, quote_id: UUID, key: UUID) -> ExchangeResponse:
    try:
        # One lock per owner serializes all their exchanges, including opposite pairs.
        lock_owner(session, user_id)
        existing = session.scalar(select(Exchange).where(Exchange.user_id == user_id,
                                                          Exchange.idempotency_key == key))
        if existing:
            if existing.quote_id != quote_id:
                raise ExchangeError(409, "idempotency_key_reused")
            response = result(existing, session.get_one(ExchangeQuote, existing.quote_id))
            session.commit()
            return response
        quote = session.scalar(select(ExchangeQuote).where(ExchangeQuote.id == quote_id,
                                                            ExchangeQuote.user_id == user_id))
        if quote is None:
            raise ExchangeError(404, "quote_not_found")
        if session.scalar(select(Exchange.id).where(Exchange.quote_id == quote_id)):
            raise ExchangeError(409, "quote_already_executed")
        if quote.expires_at <= datetime.now(timezone.utc):
            raise ExchangeError(409, "quote_expired")
        accounts = session.scalars(select(Account).where(Account.user_id == user_id,
                                   Account.id.in_([quote.source_account_id, quote.target_account_id]))
                                   .order_by(Account.id).with_for_update()
                                   .execution_options(populate_existing=True)).all()
        if len(accounts) != 2:
            raise ExchangeError(404, "account_not_found")
        by_id = {account.id: account for account in accounts}
        source, target = by_id[quote.source_account_id], by_id[quote.target_account_id]
        if source.currency != quote.source_currency or target.currency != quote.target_currency:
            raise ExchangeError(409, "quote_account_mismatch")
        if source.balance < quote.source_amount:
            raise ExchangeError(409, "insufficient_funds")
        if target.balance + quote.target_amount > BALANCE_LIMIT:
            raise ExchangeError(409, "balance_limit_exceeded")
        source.balance -= quote.source_amount
        target.balance += quote.target_amount
        exchange = Exchange(user_id=user_id, quote_id=quote.id, idempotency_key=key,
                            source_balance_after=source.balance, target_balance_after=target.balance)
        session.add(exchange)
        session.flush()
        response = result(exchange, quote)
        session.commit()
        return response
    except Exception:
        session.rollback()
        raise
