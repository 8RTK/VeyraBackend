import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.db.session import create_db_engine
from app.main import create_app


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("VEYRA_TEST_DB") != "1", reason="Set VEYRA_TEST_DB=1 to test local PostgreSQL")
def test_real_postgresql_connection():
    settings = Settings()
    engine = create_db_engine(settings)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
            assert connection.execute(text("SELECT current_database()")).scalar_one() == settings.db_name
    finally:
        engine.dispose()
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/db").status_code == 200
