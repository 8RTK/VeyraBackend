import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.db.session import create_db_engine
from app.models import User, Account
from app.models.fx import ExchangeQuote, Exchange
from app.services.exchange import confirm, ExchangeError

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.getenv("VEYRA_TEST_DB") != "1", reason="Requires PostgreSQL")]


@pytest.mark.parametrize("same_request", [True, False])
def test_concurrent_confirmations(same_request):
    engine = create_db_engine(Settings())
    schema = "test_concurrency_" + uuid4().hex
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config(str(PROJECT_ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            with Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
                user = User(email="race@example.com", password_hash="unused-test-hash")
                session.add(user)
                session.flush()
                user_id = user.id
                source = Account(user_id=user_id, currency="PLN", balance=Decimal("100"), is_default=True)
                target = Account(user_id=user_id, currency="EUR", balance=Decimal("0"), is_default=True)
                session.add_all([source, target])
                session.flush()
                quotes = [ExchangeQuote(user_id=user_id, source_currency="PLN", target_currency="EUR",
                          source_account_id=source.id, target_account_id=target.id,
                          source_amount=Decimal("80"), target_amount=Decimal("20"), rate=Decimal(".25"),
                          rate_date=datetime.now(timezone.utc).date(), table_number="test",
                          expires_at=datetime.now(timezone.utc)+timedelta(minutes=1)) for _ in range(2)]
                session.add_all(quotes)
                session.commit()
                ids = [q.id for q in quotes]
        barrier = Barrier(2)
        key = uuid4()

        def worker(index):
            with engine.connect() as connection:
                connection.execute(text(f'SET search_path TO "{schema}"'))
                connection.commit()
                try:
                    with Session(connection, expire_on_commit=False) as session:
                        barrier.wait(timeout=10)
                        try:
                            return str(confirm(session, user_id, ids[0 if same_request else index],
                                               key if same_request else uuid4()).id)
                        except ExchangeError as error:
                            return error.code
                finally:
                    connection.rollback()
                    connection.execute(text('SET search_path TO public'))
                    connection.commit()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(worker, (0, 1)))
        if same_request:
            assert results[0] == results[1]
        else:
            assert results.count("insufficient_funds") == 1
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            balances = dict(connection.execute(select(Account.currency, Account.balance)).all())
            assert balances == {"PLN": Decimal("20"), "EUR": Decimal("20")}
            assert len(connection.execute(select(Exchange.id)).all()) == 1
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
