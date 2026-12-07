"""Local deployment with a checked custom-format backup; never prints credentials."""
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.config import Settings, PROJECT_ROOT
from app.db.session import create_db_engine


def main():
    settings = Settings()
    engine = create_db_engine(settings)
    directory = PROJECT_ROOT / 'backups'
    directory.mkdir(exist_ok=True)
    backup = directory / ('veyra_before_v2_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S') + '.dump')
    env = os.environ.copy()
    env.update(PGHOST=settings.db_host, PGPORT=str(settings.db_port), PGDATABASE=settings.db_name,
               PGUSER=settings.db_user, PGPASSWORD=settings.db_password.get_secret_value())
    binaries = Path('C:/Program Files/PostgreSQL/18/bin')
    subprocess.run([str(binaries/'pg_dump.exe'), '--format=custom', '--file', str(backup)], env=env, check=True)
    listing = subprocess.run([str(binaries/'pg_restore.exe'), '--list', str(backup)],
                             capture_output=True, check=True)
    assert backup.stat().st_size > 0 and b'accounts' in listing.stdout
    # Decode every archived data block to SQL without executing it.
    subprocess.run([str(binaries/'pg_restore.exe'), '--file', os.devnull, str(backup)], check=True)
    print('Backup archive verified:', backup.name)
    with engine.connect() as c:
        before = c.execute(text('SELECT id,user_id,currency,balance FROM accounts ORDER BY id')).all()
        counts = {table: c.execute(text(f'SELECT count(*) FROM {table}')).scalar_one()
                  for table in ('users', 'exchange_quotes', 'exchanges')}
    config = Config(str(PROJECT_ROOT/'alembic.ini'))
    command.upgrade(config, 'head')
    command.check(config)
    with engine.connect() as c:
        after = {row.id: tuple(row) for row in c.execute(text('SELECT id,user_id,currency,balance FROM accounts'))}
        assert all(after[row.id] == tuple(row) for row in before)
        for table, count in counts.items():
            assert c.execute(text(f'SELECT count(*) FROM {table}')).scalar_one() == count
        print('Revision:', c.execute(text('SELECT version_num FROM alembic_version')).scalar_one())
    engine.dispose()
    print('Existing balances, account IDs and row counts preserved.')


if __name__ == '__main__':
    main()
