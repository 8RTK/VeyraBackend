import hashlib
from datetime import datetime, timezone
from uuid import UUID

import jwt
from sqlalchemy import String, and_, cast, literal, or_, select, tuple_, union_all
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DomainError
from app.models import Exchange, ExchangeQuote, Transfer
from app.schemas.transactions import TransactionItem, TransactionPage, TransactionQuery

CURSOR_AUDIENCE = "veyra-transaction-history"


def list_transactions(session: Session, user_id: int, query: TransactionQuery,
                      settings: Settings) -> TransactionPage:
    try:
        for name in ("from_at", "to_at"):
            value = getattr(query, name)
            if value is not None:
                setattr(query, name, value.astimezone(timezone.utc))
    except OverflowError:
        raise DomainError(422, "invalid_date_range") from None
    if query.from_at is not None and query.to_at is not None and query.from_at >= query.to_at:
        raise DomainError(422, "invalid_date_range")
    filters = hashlib.sha256(query.model_dump_json(exclude={"cursor", "limit"}).encode()).hexdigest()
    secret = settings.jwt_secret.get_secret_value()
    position = None
    if query.cursor is not None:
        try:
            claims = jwt.decode(query.cursor, secret, algorithms=["HS256"], audience=CURSOR_AUDIENCE)
            if claims["sub"] != str(user_id) or claims["filters"] != filters or claims["version"] != 1:
                raise ValueError
            timestamp, operation_id, kind = claims["position"]
            position = (datetime.fromisoformat(timestamp), UUID(operation_id), kind)
            if position[0].utcoffset() is None or kind not in ("transfer", "exchange"):
                raise ValueError
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError, AttributeError):
            raise DomainError(400, "invalid_cursor") from None

    transfers = select(
        Transfer.id, literal("transfer").label("type"), Transfer.created_at, Transfer.description,
        Transfer.source_account_id, Transfer.target_account_id,
        Transfer.currency.label("source_currency"), Transfer.currency.label("target_currency"),
        Transfer.amount.label("source_amount"), Transfer.amount.label("target_amount"),
    ).where(Transfer.user_id == user_id)
    exchanges = select(
        Exchange.id, literal("exchange").label("type"), Exchange.created_at,
        cast(literal(None), String).label("description"),
        ExchangeQuote.source_account_id, ExchangeQuote.target_account_id,
        ExchangeQuote.source_currency, ExchangeQuote.target_currency,
        ExchangeQuote.source_amount, ExchangeQuote.target_amount,
    ).join(ExchangeQuote, Exchange.quote_id == ExchangeQuote.id).where(
        Exchange.user_id == user_id, ExchangeQuote.user_id == user_id,
    )
    sources = {"transfer": transfers, "exchange": exchanges}
    operations = (sources[query.type] if query.type else union_all(*sources.values())).subquery()
    columns = operations.c
    statement = select(operations)
    if query.account_id is not None and query.currency is not None:
        statement = statement.where(or_(
            and_(columns.source_account_id == query.account_id, columns.source_currency == query.currency),
            and_(columns.target_account_id == query.account_id, columns.target_currency == query.currency),
        ))
    elif query.account_id is not None:
        statement = statement.where(or_(columns.source_account_id == query.account_id,
                                        columns.target_account_id == query.account_id))
    elif query.currency is not None:
        statement = statement.where(or_(columns.source_currency == query.currency,
                                        columns.target_currency == query.currency))
    if query.from_at is not None:
        statement = statement.where(columns.created_at >= query.from_at)
    if query.to_at is not None:
        statement = statement.where(columns.created_at < query.to_at)
    if query.q is not None:
        statement = statement.where(or_(
            columns.description.icontains(query.q, autoescape=True),
            cast(columns.id, String).icontains(query.q, autoescape=True),
        ))
    if position is not None:
        statement = statement.where(tuple_(columns.created_at, columns.id, columns.type) < tuple_(*position))
    statement = statement.order_by(columns.created_at.desc(), columns.id.desc(), columns.type.desc())
    rows = session.execute(statement.limit(query.limit + 1)).mappings().all()
    items = [TransactionItem.model_validate(row) for row in rows[:query.limit]]
    cursor = None
    if len(rows) > query.limit:
        last = items[-1]
        cursor = jwt.encode(
            {"aud": CURSOR_AUDIENCE, "sub": str(user_id), "filters": filters, "version": 1,
             "position": [last.created_at.isoformat(), str(last.id), last.type]},
            secret, algorithm="HS256",
        )
    return TransactionPage(items=items, next_cursor=cursor)
