from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import DUMMY_HASH, password_hasher
from app.models import Account, User
from app.repositories.users import find_user_by_email
from app.schemas.auth import RegisterRequest


class EmailAlreadyRegistered(Exception):
    pass


def register_user(session: Session, credentials: RegisterRequest) -> User:
    user = User(email=str(credentials.email),
                password_hash=password_hasher.hash(credentials.password.get_secret_value()))
    try:
        with session.begin():
            session.add(user)
            session.flush()
            session.add(Account(user_id=user.id, currency="PLN", balance=Decimal("10000.00"),
                                name="Główny PLN", is_default=True))
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "uq_users_email":
            raise EmailAlreadyRegistered from None
        raise
    return user


def authenticate_user(session: Session, email: str, password: str) -> User | None:
    user = find_user_by_email(session, email)
    valid = password_hasher.verify(password, user.password_hash if user else DUMMY_HASH)
    return user if user and valid else None
