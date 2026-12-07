from app.core.config import Settings
from app.db.session import create_db_engine, create_session_factory
from app.services.demo import create_demo_user


def main() -> None:
    settings = Settings()
    engine = create_db_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            created = create_demo_user(session, settings)
        print("Demo account created." if created else "Demo account already exists; nothing changed.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
