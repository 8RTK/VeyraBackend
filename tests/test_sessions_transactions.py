import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.core.security import issue_access_token
from app.models import AuthSession
from app.services.rates import get_rate_provider
from test_auth import PASSWORD, auth_client, headers, login, pytestmark, register
from test_fx import FixedProvider


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def refresh_body(tokens):
    return {"refresh_token": tokens["refresh_token"]}


def test_access_accepts_legacy_tokens_and_checks_session_ownership(auth_client):
    client, connection, settings = auth_client
    alice = register(client).json()
    bob = register(client, "bob@example.com").json()
    login(client)
    session_id = connection.execute(select(AuthSession.id)).scalar_one()

    legacy = issue_access_token(alice["id"], settings)
    profile = client.get("/users/me", headers={"Authorization": f"Bearer {legacy}"})
    assert profile.status_code == 200
    assert profile.json() == alice

    mismatched = issue_access_token(bob["id"], settings, session_id=session_id)
    response = client.get("/users/me", headers={"Authorization": f"Bearer {mismatched}"})
    assert response.status_code == 401


def test_refresh_rotation_logout_and_expiry(auth_client):
    client, connection, _ = auth_client
    register(client)
    original = login(client).json()
    stored = connection.execute(select(AuthSession.refresh_hash)).scalar_one()
    assert stored == hashlib.sha256(original["refresh_token"].encode()).hexdigest()
    assert original["refresh_expires_in"] == 30 * 24 * 60 * 60

    response = client.post("/auth/refresh", json=refresh_body(original))
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    rotated = response.json()
    assert rotated["refresh_token"] != original["refresh_token"]
    assert client.post("/auth/refresh", json=refresh_body(original)).json() == {
        "detail": "invalid_refresh_token",
    }
    assert client.get("/users/me", headers=bearer(rotated)).status_code == 200
    separate = login(client).json()

    for _ in range(2):
        result = client.post("/auth/logout", json=refresh_body(rotated))
        assert result.status_code == 204
        assert result.content == b""
    for tokens in (original, rotated):
        assert client.get("/users/me", headers=bearer(tokens)).status_code == 401
    assert client.post("/auth/refresh", json=refresh_body(rotated)).status_code == 401
    assert client.get("/users/me", headers=bearer(separate)).status_code == 200

    connection.execute(update(AuthSession).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert client.post("/auth/refresh", json=refresh_body(separate)).status_code == 401
    assert client.get("/users/me", headers=bearer(separate)).status_code == 401


@pytest.mark.parametrize("action", ["change", "revoke", "reset"])
def test_pin_mutations_revoke_device_sessions(auth_client, action):
    client, _, _ = auth_client
    register(client)
    auth = headers(client)
    pin = "012345"
    device = client.post("/auth/pin/devices", headers=auth,
                         json={"name": "Phone", "password": PASSWORD, "pin": pin}).json()
    device_id = device["device"]["id"]
    pin_login = client.post("/auth/pin/login", json={
        "device_id": device_id, "device_secret": device["device_secret"], "pin": pin,
    })
    assert pin_login.status_code == 200
    rotated = client.post("/auth/refresh", json=refresh_body(pin_login.json()))
    assert rotated.status_code == 200
    assert client.get("/users/me", headers=bearer(rotated.json())).status_code == 200
    device_url = f"/auth/pin/devices/{device_id}"
    if action == "change":
        result = client.put(f"{device_url}/pin", headers=auth, json={"password": PASSWORD, "pin": "123456"})
        assert result.status_code == 200
    elif action == "revoke":
        assert client.delete(device_url, headers=auth).status_code == 204
    else:
        assert client.post("/auth/pin/reset", headers=auth, json={"password": PASSWORD}).status_code == 204
    assert client.get("/users/me", headers=bearer(rotated.json())).status_code == 401
    assert client.post("/auth/refresh", json=refresh_body(rotated.json())).status_code == 401
    assert client.get("/users/me", headers=auth).status_code == 200


def test_transaction_history_filters_keyset_and_isolation(auth_client):
    client, _, _ = auth_client
    client.app.dependency_overrides[get_rate_provider] = FixedProvider
    register(client)
    auth = headers(client)
    register(client, "bob@example.com")
    bob = headers(client, "bob@example.com")
    source = client.get("/accounts/me", headers=auth).json()["account_id"]
    pln = client.post("/accounts", headers=auth, json={"currency": "PLN", "name": "Target"}).json()["account_id"]
    eur = client.post("/accounts", headers=auth, json={"currency": "EUR", "name": "Euro"}).json()["account_id"]
    transfer = client.post("/accounts/transfers", headers={**auth, "Idempotency-Key": str(uuid4())}, json={
        "source_account_id": source, "target_account_id": pln, "amount": "15.00", "description": "Trip 100%",
    }).json()
    quote = client.post("/fx/quotes", headers=auth, json={
        "source_account_id": source, "target_account_id": eur, "amount": "100.00",
    }).json()
    exchange = client.post("/fx/exchanges", headers={**auth, "Idempotency-Key": str(uuid4())},
                           json={"quote_id": quote["id"]}).json()

    def history(params=None, credentials=auth):
        return client.get("/transactions", headers=credentials, params=params)

    first = history({"limit": 1}).json()
    cursor = first["next_cursor"]
    second = history({"cursor": cursor}).json()
    assert second["next_cursor"] is None
    both = first["items"] + second["items"]
    assert both == history().json()["items"]
    assert {item["id"] for item in both} == {transfer["id"], exchange["id"]}
    assert history({"q": "trip 100%"}).json()["items"][0]["source_amount"] == "15.00"
    assert history({"q": "Trip 100_"}).json()["items"] == []
    assert history({"q": exchange["id"].upper()[:12]}).json()["items"][0]["description"] is None
    assert history({"type": "transfer", "account_id": pln}).json()["items"][0]["id"] == transfer["id"]
    assert history({"account_id": eur, "currency": "PLN"}).json()["items"] == []
    assert history({"account_id": eur, "currency": "EUR"}).json()["items"][0]["id"] == exchange["id"]
    timestamp = both[0]["created_at"]
    assert history({"from_at": timestamp}).json()["items"]
    assert all(item["created_at"] < timestamp for item in history({"to_at": timestamp}).json()["items"])
    assert history({"from_at": timestamp, "to_at": timestamp}).json()["detail"] == "invalid_date_range"
    for invalid in (history({"cursor": cursor, "type": "transfer"}),
                    history({"cursor": cursor + "invalid"}),
                    history({"cursor": cursor}, bob)):
        assert invalid.status_code == 400
        assert invalid.json() == {"detail": "invalid_cursor"}
    assert history(credentials=bob).json() == {"items": [], "next_cursor": None}
