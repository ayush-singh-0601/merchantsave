from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from .models import Base


class Database:
    def __init__(self, url: str):
        if url.startswith("sqlite:///") and ":memory:" not in url:
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        options = {"connect_args": {"check_same_thread": False, "timeout": 15}}
        if ":memory:" in url:
            options["poolclass"] = StaticPool
        self.engine = create_engine(url, **options)

        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")

        self.factory = sessionmaker(self.engine, expire_on_commit=False)

    def migrate(self):
        # Versioned, idempotent initial migration. Later schema changes add a new version here.
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY)"))
            if not connection.execute(text("SELECT 1 FROM schema_versions WHERE version=1")).first():
                Base.metadata.create_all(connection)
                connection.execute(text("INSERT INTO schema_versions(version) VALUES (1)"))
            if not connection.execute(text("SELECT 1 FROM schema_versions WHERE version=2")).first():
                Base.metadata.create_all(connection)
                connection.execute(text("INSERT INTO schema_versions(version) VALUES (2)"))
            if not connection.execute(text("SELECT 1 FROM schema_versions WHERE version=3")).first():
                if "configured_rental_inr" not in {c["name"] for c in inspect(connection).get_columns("devices")}:
                    connection.execute(text("ALTER TABLE devices ADD COLUMN configured_rental_inr FLOAT NOT NULL DEFAULT 99"))
                connection.execute(text("INSERT INTO schema_versions(version) VALUES (3)"))

    @contextmanager
    def transaction(self):
        with self.factory() as db:
            try:
                # Serialize read-check-write transactions, including across worker processes.
                db.execute(text("BEGIN IMMEDIATE"))
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
