from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.repositories.health import ping_database


def database_available(engine: Engine) -> bool:
    try:
        ping_database(engine)
    except SQLAlchemyError:
        return False
    return True
