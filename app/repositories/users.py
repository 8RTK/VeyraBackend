from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, User


def find_user_by_email(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == email))


def find_account(session: Session, user_id: int) -> Account | None:
    return session.scalar(select(Account).where(Account.user_id == user_id, Account.currency == "PLN",
                                                Account.is_default.is_(True)))
