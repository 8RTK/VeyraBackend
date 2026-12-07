from datetime import date, datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from app.api.dependencies import CurrentUser, SessionDependency
from app.schemas.fx import (ConfirmRequest, Currency, ExchangeResponse, LatestRates,
                            QuoteRequest, QuoteResponse, RateHistory)
from app.services import exchange
from app.services.rates import NbpProvider, get_rate_provider
from app.services.rate_chart import render_chart

router = APIRouter(tags=["Currencies"])
Provider = Annotated[NbpProvider, Depends(get_rate_provider)]


@router.get("/fx/rates", response_model=LatestRates)
def latest_rates(provider: Provider) -> LatestRates:
    return provider.latest()


def history_data(provider: NbpProvider, base: Currency, quote: Currency,
                 start: date, end: date) -> RateHistory:
    if base == quote or start > end or (end - start).days > 365 or start < date(2002, 1, 2) or end > datetime.now(timezone.utc).date():
        raise HTTPException(422, "Use different currencies and a past date range of at most 366 days")
    return provider.history(base, quote, start, end)


@router.get("/fx/history", response_model=RateHistory)
def history(provider: Provider, start: date, end: date,
            base: Currency = "EUR", quote: Currency = "PLN") -> RateHistory:
    return history_data(provider, base, quote, start, end)


@router.get("/fx/chart", response_class=Response,
            responses={200: {"content": {"image/svg+xml": {}}}})
def chart(provider: Provider, start: date, end: date,
          base: Currency = "EUR", quote: Currency = "PLN") -> Response:
    return Response(render_chart(history_data(provider, base, quote, start, end)),
                    media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=300"})


@router.post("/fx/quotes", response_model=QuoteResponse, status_code=201)
def quote(data: QuoteRequest, user: CurrentUser, session: SessionDependency,
          provider: Provider) -> QuoteResponse:
    return QuoteResponse.model_validate(exchange.create_quote(session, user.id, data, provider))


@router.post("/fx/exchanges", response_model=ExchangeResponse)
def execute(data: ConfirmRequest, user: CurrentUser, session: SessionDependency,
            idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")]) -> ExchangeResponse:
    return exchange.confirm(session, user.id, data.quote_id, idempotency_key)


@router.get("/fx/exchanges", response_model=list[ExchangeResponse])
def exchanges(user: CurrentUser, session: SessionDependency,
              limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)) -> list[ExchangeResponse]:
    return exchange.list_exchanges(session, user.id, limit, offset)
