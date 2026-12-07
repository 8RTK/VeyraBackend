from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select, func

from test_auth import auth_client, register, headers, pytestmark
from app.models import Account
from app.models.fx import Exchange, ExchangeQuote
from app.schemas.fx import LatestRates
from app.services.rates import NbpProvider, RatesUnavailable, cross_rate, get_rate_provider


class FixedProvider(NbpProvider):
    def latest(self):
        return LatestRates(date=date.today(), table_number="test-table",
                           rates_in_pln={"PLN": Decimal(1), "EUR": Decimal(4), "USD": Decimal(5)},
                           fetched_at=datetime.now(timezone.utc))


@pytest.fixture
def fx_client(auth_client):
    client, connection, _ = auth_client
    client.app.dependency_overrides[get_rate_provider] = FixedProvider
    register(client)
    return client, connection, headers(client)


def quote(client, auth, amount="100.00", source="PLN", target="EUR"):
    return client.post("/fx/quotes", headers=auth, json={"source_currency": source,
                       "target_currency": target, "amount": amount})


def execute(client, auth, quote_id, key=None):
    return client.post("/fx/exchanges", headers={**auth, "Idempotency-Key": str(key or uuid4())},
                       json={"quote_id": quote_id})


def test_exchange_and_retry(fx_client):
    client, connection, auth = fx_client
    response = quote(client, auth)
    assert response.status_code == 201
    data = response.json()
    assert Decimal(data["target_amount"]) == Decimal("25.00")
    key = uuid4()
    first = execute(client, auth, data["id"], key)
    assert first.status_code == 200
    assert execute(client, auth, data["id"], key).json() == first.json()
    assert execute(client, auth, data["id"]).status_code == 409
    balances = {a["currency"]: a["balance"] for a in client.get("/accounts", headers=auth).json()}
    assert balances == {"PLN": "9900.00", "EUR": "25.00"}
    assert len(client.get("/fx/exchanges", headers=auth).json()) == 1
    other = quote(client, auth).json()
    assert execute(client, auth, other["id"], key).json()["detail"] == "idempotency_key_reused"


def test_insufficient_expired_and_isolation(fx_client):
    client, connection, auth = fx_client
    data = quote(client, auth, "20000.00").json()
    assert execute(client, auth, data["id"]).json()["detail"] == "insufficient_funds"
    assert connection.execute(select(func.count()).select_from(Exchange)).scalar_one() == 0
    assert connection.execute(select(func.count()).select_from(Account)).scalar_one() == 2
    data = quote(client, auth).json()
    register(client, "bob@example.com")
    bob = headers(client, "bob@example.com")
    assert execute(client, bob, data["id"]).status_code == 404
    assert client.get("/fx/exchanges", headers=bob).json() == []
    connection.execute(ExchangeQuote.__table__.update().values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    assert execute(client, auth, data["id"]).json()["detail"] == "quote_expired"


@pytest.mark.parametrize("amount,source,target", [
    ("0", "PLN", "EUR"), ("-1", "PLN", "EUR"), ("1.001", "PLN", "EUR"),
    ("NaN", "PLN", "EUR"), ("100", "PLN", "PLN"), ("100", "GBP", "EUR"),
    ("1000001", "PLN", "EUR"), ("0.01", "PLN", "USD")])
def test_invalid_quotes(fx_client, amount, source, target):
    client, _, auth = fx_client
    assert quote(client, auth, amount, source, target).status_code == 422


def test_provider_failure_and_auth(fx_client):
    client, _, auth = fx_client
    with patch.object(FixedProvider, "latest", side_effect=RatesUnavailable()):
        assert quote(client, auth).status_code == 503
    assert quote(client, {}).status_code == 401
    assert client.get("/fx/exchanges").status_code == 401


def test_rollback_on_failure(fx_client):
    client, connection, auth = fx_client
    data = quote(client, auth).json()
    with patch("app.services.exchange.result", side_effect=RuntimeError("failure")):
        with pytest.raises(RuntimeError):
            execute(client, auth, data["id"])
    assert connection.execute(select(Account.balance).where(Account.currency == "PLN")).scalar_one() == Decimal("10000.00")
    assert connection.execute(select(func.count()).select_from(Exchange)).scalar_one() == 0
