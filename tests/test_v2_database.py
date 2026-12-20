from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text, select
from sqlalchemy.orm import Session

from test_auth import pytestmark
from app.core.config import Settings, PROJECT_ROOT
from app.core.security import password_hasher
from app.db.session import create_db_engine
from app.models import Account, DeviceBinding
from app.services import auth_sessions, pin
from app.services.accounts import transfer
from app.schemas.accounts_v2 import TransferRequest
from app.core.errors import DomainError


@pytest.mark.parametrize('operation', ['transfer', 'pin', 'refresh'])
def test_migration_and_concurrent_operations(operation):
    engine=create_db_engine(Settings())
    schema='test_v2_'+uuid4().hex
    password=uuid4().hex
    try:
        with engine.begin() as c:
            c.execute(text(f'CREATE SCHEMA "{schema}"'))
            c.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config=Config(str(PROJECT_ROOT/'alembic.ini'))
            config.attributes['connection']=c
            command.upgrade(config,'018e993fb2ff')
            uid=c.execute(text('INSERT INTO users(email,password_hash) VALUES (:e,:p) RETURNING id'),
                          {'e':'parallel@example.com','p':password_hasher.hash(password)}).scalar_one()
            aid=c.execute(text("INSERT INTO accounts(user_id,currency,balance) VALUES (:u,'PLN',100) RETURNING id"),{'u':uid}).scalar_one()
            qid=uuid4()
            c.execute(text("""INSERT INTO exchange_quotes(id,user_id,source_currency,target_currency,source_amount,target_amount,rate,rate_date,table_number,expires_at)
                VALUES (:id,:u,'PLN','EUR',40,10,.25,CURRENT_DATE,'test',CURRENT_TIMESTAMP+interval '1 minute')"""),{'id':qid,'u':uid})
            command.upgrade(config, '9c4758cb9831')
            c.execute(text("UPDATE accounts SET name = 'Travel' WHERE currency = 'EUR'"))
            command.upgrade(config, 'head')
            names = dict(c.execute(select(Account.currency, Account.name)).all())
            assert names == {"PLN": "Główny PLN", "EUR": "Travel"}
            account=c.execute(text('SELECT id,balance,is_default FROM accounts WHERE id=:id'),{'id':aid}).one()
            assert account.id==aid and account.balance==100 and account.is_default
            quote=c.execute(text('SELECT source_account_id,target_account_id FROM exchange_quotes WHERE id=:id'),{'id':qid}).one()
            assert quote.source_account_id==aid and quote.target_account_id is not None
            command.check(config)
            with Session(c,join_transaction_mode='create_savepoint',expire_on_commit=False) as session:
                second=Account(user_id=uid,currency='PLN',name='Target',balance=0,is_default=False)
                session.add(second)
                session.commit()
                target_id=second.id
                device=pin.enroll(session,uid,'Phone',password,'482619')
                if operation == 'refresh':
                    settings = Settings()
                    refresh_token = pin.login(session, device.device.id, device.device_secret,
                                              '482619', settings).refresh_token
        barrier=Barrier(6 if operation=='pin' else 2)
        key=uuid4()
        def worker(_):
            with engine.connect() as c:
                c.execute(text(f'SET search_path TO "{schema}"'))
                c.commit()
                try:
                    with Session(c,expire_on_commit=False) as session:
                        barrier.wait(timeout=15)
                        try:
                            if operation=='pin':
                                pin.login(session,device.device.id,device.device_secret,'000000',Settings())
                            elif operation == 'refresh':
                                auth_sessions.refresh(session, refresh_token, settings)
                                return 'rotated'
                            else:
                                return str(transfer(session,uid,TransferRequest(source_account_id=aid,target_account_id=target_id,amount='80.00'),key).id)
                        except DomainError as error:
                            return error.code
                finally:
                    c.rollback()
                    c.execute(text('SET search_path TO public'))
                    c.commit()
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(worker,range(barrier.parties)))
        with engine.begin() as c:
            c.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            if operation=='pin':
                assert set(results)=={'pin_authentication_failed'}
                assert c.execute(select(DeviceBinding.failures)).scalar_one()==5
                assert c.execute(select(DeviceBinding.locked_until)).scalar_one()>datetime.now(timezone.utc)
            elif operation == 'refresh':
                assert sorted(results) == ['invalid_refresh_token', 'rotated']
            else:
                assert results[0]==results[1]
                assert c.execute(select(Account.balance).where(Account.id==aid)).scalar_one()==20
                assert c.execute(select(Account.balance).where(Account.id==target_id)).scalar_one()==80
    finally:
        with engine.begin() as c:
            c.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
