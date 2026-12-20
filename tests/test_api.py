from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app(Settings(_env_file=None, app_env="development"))) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "application": "Veyra Backend"}


def test_demo(client):
    response = client.get("/demo/account")
    assert response.status_code == 200
    assert response.json() == {"account_id": 1, "currency": "PLN", "balance": "15000.00"}


def test_database_available(client):
    with patch("app.services.health.ping_database") as ping:
        response = client.get("/health/db")
    ping.assert_called_once_with(client.app.state.db_engine)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "available"}


def test_database_unavailable_does_not_expose_credentials(client):
    with patch("app.services.health.ping_database", side_effect=OperationalError(
        "SELECT 1", {}, Exception("password=secret localhost veyra_app")
    )):
        response = client.get("/health/db")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


@pytest.mark.parametrize("environment", ["test", "production"])
def test_demo_absent_outside_development(environment):
    with TestClient(create_app(Settings(_env_file=None, app_env=environment))) as client:
        assert client.get("/demo/account").status_code == 404
        assert "/demo/account" not in client.get("/openapi.json").json()["paths"]


def test_swagger_and_openapi(client):
    assert client.get("/docs").status_code == 200
    assert set(client.get("/openapi.json").json()["paths"]) == {
        "/health", "/health/db", "/demo/account", "/auth/register", "/auth/login",
        "/auth/refresh", "/auth/logout", "/transactions",
        "/users/me", "/accounts/me", "/accounts", "/fx/rates", "/fx/history",
        "/fx/chart", "/fx/quotes", "/fx/exchanges", "/accounts/{account_id}", "/accounts/transfers",
        "/auth/pin/demo-device", "/auth/pin/devices", "/auth/pin/login", "/auth/pin/status", "/auth/pin/reset",
        "/auth/pin/devices/{device_id}", "/auth/pin/devices/{device_id}/pin"
    }
