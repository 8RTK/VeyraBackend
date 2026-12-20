import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import PROJECT_ROOT, Settings
from app.core.security import password_hasher
from app.db.session import create_db_engine
from app.main import create_app
from app.models import Account, User

pytestmark = [pytest.mark.integration, pytest.mark.skipif(
    os.getenv("VEYRA_TEST_DB") != "1", reason="Requires local PostgreSQL: VEYRA_TEST_DB=1"
)]
PASSWORD = "Test-password-12345"


@pytest.fixture
def auth_client():
    settings = Settings(jwt_secret=SecretStr(uuid4().hex + uuid4().hex))
    engine = create_db_engine(settings)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            schema = "test_" + uuid4().hex
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config(str(PROJECT_ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

            def test_session():
                with Session(connection, expire_on_commit=False,
                             join_transaction_mode="create_savepoint") as session:
                    yield session

            application = create_app(settings)
            application.dependency_overrides[get_session] = test_session
            with TestClient(application) as client:
                yield client, connection, settings
        finally:
            transaction.rollback()
    engine.dispose()


def register(client, email="alice@example.com"):
    return client.post("/auth/register", json={"email": email, "password": PASSWORD})


def login(client, email="alice@example.com", password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def headers(client, email="alice@example.com"):
    response = login(client, email)
    assert response.status_code == 200
    assert response.json()["expires_in"] == 900
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_registration_hash_and_initial_account(auth_client):
    client, connection, _ = auth_client
    response = register(client)
    assert response.status_code == 201
    assert set(response.json()) == {"id", "email", "created_at"}
    hashed = connection.execute(select(User.password_hash)).scalar_one()
    assert hashed.startswith("$argon2id$")
    assert password_hasher.verify(PASSWORD, hashed)
    assert connection.execute(select(Account.balance)).scalar_one() == Decimal("10000.00")
    account = client.get("/accounts/me", headers=headers(client)).json()
    assert account["balance"] == "10000.00"
    assert account["currency"] == "PLN"


def test_duplicate_email_case_insensitive_and_no_second_account(auth_client):
    client, connection, _ = auth_client
    assert register(client).status_code == 201
    assert register(client, "ALICE@EXAMPLE.COM").status_code == 409
    for model in (User, Account):
        assert connection.execute(select(func.count()).select_from(model)).scalar_one() == 1
    for _ in range(2):
        assert login(client).status_code == 200
    assert connection.execute(select(Account.balance)).scalar_one() == Decimal("10000.00")


@pytest.mark.parametrize("email,password", [
    ("alice@example.com", "wrong-password"), ("nobody@example.com", PASSWORD)
])
def test_invalid_login(auth_client, email, password):
    client, _, _ = auth_client
    register(client)
    response = login(client, email, password)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


@pytest.mark.parametrize("data", [
    {"email": "invalid", "password": PASSWORD},
    {"email": "alice@example.com", "password": "Ab9!"},
    {"email": "alice@example.com", "password": PASSWORD, "balance": "999999.00"},
])
def test_validation_no_password_echo(auth_client, data):
    client, connection, _ = auth_client
    response = client.post("/auth/register", json=data)
    assert response.status_code == 422
    assert data["password"] not in response.text
    assert connection.execute(select(func.count()).select_from(User)).scalar_one() == 0


@pytest.mark.parametrize("path", ["/users/me", "/accounts/me"])
@pytest.mark.parametrize("authorization", [None, "Bearer broken", "Basic abc"])
def test_authorization_required(auth_client, path, authorization):
    client, _, _ = auth_client
    response = client.get(path, headers={"Authorization": authorization} if authorization else {})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_two_users_isolation(auth_client):
    client, connection, _ = auth_client
    alice = register(client).json()
    bob = register(client, "bob@example.com").json()
    alice_headers = headers(client)
    bob_headers = headers(client, "bob@example.com")
    alice_account = client.get("/accounts/me", headers=alice_headers).json()
    bob_account = client.get("/accounts/me", headers=bob_headers).json()
    assert alice_account["account_id"] != bob_account["account_id"]
    assert alice_account["balance"] == bob_account["balance"] == "10000.00"
    # A test-only SQL change makes cross-account leakage observable.
    connection.execute(Account.__table__.update().where(Account.user_id == bob["id"])
                       .values(balance=Decimal("123.45")))
    assert client.get("/accounts/me", headers=alice_headers,
                      params={"user_id": bob["id"]}).json() == alice_account
    assert client.get("/accounts/me", headers=bob_headers).json()["balance"] == "123.45"
    assert client.get("/users/me", headers=alice_headers).json()["id"] == alice["id"]
    assert client.get("/users/me", headers=bob_headers).json()["id"] == bob["id"]


@pytest.mark.parametrize("kind", ["expired", "wrong_signature", "wrong_type", "unknown_user"])
def test_invalid_signed_tokens(auth_client, kind):
    client, _, settings = auth_client
    user = register(client).json()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user["id"]), "iat": now, "exp": now + timedelta(minutes=15),
               "jti": uuid4().hex, "type": "access", "iss": "veyra-backend", "aud": "veyra-api"}
    if kind == "expired":
        payload["exp"] = now - timedelta(minutes=1)
    if kind == "wrong_type":
        payload["type"] = "refresh"
    if kind == "unknown_user":
        payload["sub"] = "2147483647"
    secret = uuid4().hex if kind == "wrong_signature" else settings.jwt_secret.get_secret_value()
    token = jwt.encode(payload, secret, algorithm="HS256")
    assert client.get("/accounts/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_registration_atomic_on_account_failure(auth_client):
    client, connection, _ = auth_client
    from app.services.auth import register_user
    from app.schemas.auth import RegisterRequest
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        with patch("app.services.auth.Account", side_effect=RuntimeError("simulated failure")):
            with pytest.raises(RuntimeError):
                register_user(session, RegisterRequest(email="alice@example.com", password=PASSWORD))
    assert connection.execute(select(func.count()).select_from(User)).scalar_one() == 0
    assert connection.execute(select(func.count()).select_from(Account)).scalar_one() == 0


def test_demo_seed_and_login(auth_client):
    from app.services.demo import create_demo_user
    client, connection, settings = auth_client
    settings.demo_password = SecretStr("test")
    for expected in (True, False):
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            assert create_demo_user(session, settings) is expected
    response = client.post("/auth/login", json={"login": "test", "password": "test"})
    assert response.status_code == 200
    auth = {"Authorization": "Bearer " + response.json()["access_token"]}
    assert client.get("/accounts/me", headers=auth).json()["balance"] == "10000.00"
    assert client.post("/auth/register", json={"email": "other@example.com", "password": "test"}).status_code == 422
    settings.app_env = "production"
    assert client.post("/auth/login", json={"email": "test", "password": "test"}).status_code == 401
    assert client.post("/auth/login", json={"email": "test@demo.example.com", "password": "test"}).status_code == 401
    assert client.get("/accounts/me", headers=auth).status_code == 401
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        with pytest.raises(ValueError):
            create_demo_user(session, settings)


def test_demo_device_requires_development_demo_account_and_password(auth_client):
    from app.services.demo import create_demo_user

    client, connection, settings = auth_client
    settings.demo_password = SecretStr(PASSWORD)
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        create_demo_user(session, settings)
    register(client)
    regular_auth = headers(client)
    demo_auth = headers(client, "test")
    path = "/auth/pin/demo-device"
    proof = {"password": PASSWORD}
    assert client.post(path, headers=regular_auth, json=proof).status_code == 403
    assert client.post(path, headers=demo_auth, json={"password": "wrong"}).status_code == 401
    result = client.post(path, headers=demo_auth, json=proof)
    assert result.status_code == 201
    binding = result.json()
    pin_login = client.post("/auth/pin/login", json={
        "device_id": binding["device"]["id"],
        "device_secret": binding["device_secret"],
        "pin": "1234",
    })
    assert pin_login.status_code == 200
    settings.app_env = "production"
    assert client.post("https://testserver" + path, headers=regular_auth, json=proof).status_code == 403
    assert client.post("https://testserver" + path, headers=demo_auth, json=proof).status_code == 401
