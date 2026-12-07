from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.demo import DEMO_EMAIL
from app.core.security import password_hasher
from app.models import Account, User
from app.repositories.users import find_user_by_email


def create_demo_user(session: Session, settings: Settings) -> bool:
    if settings.app_env != "development" or settings.demo_password is None:
        raise ValueError("Requires development environment and DEMO_PASSWORD in .env")
    with session.begin():
        if find_user_by_email(session, DEMO_EMAIL) is not None:
            return False
        user = User(email=DEMO_EMAIL, password_hash=password_hasher.hash(
            settings.demo_password.get_secret_value()
        ))
        session.add(user)
        session.flush()
        session.add(Account(user_id=user.id, currency="PLN", balance=Decimal("10000.00"),
                            name="Główny PLN", is_default=True))
    return True
