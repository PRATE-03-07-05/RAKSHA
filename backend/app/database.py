"""SQLAlchemy engine / session factory for PostgreSQL."""
from collections.abc import AsyncIterator
from hashlib import blake2b

from anyio import CapacityLimiter, to_thread
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

settings = get_settings()

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_timeout=5, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
request_slots = CapacityLimiter(14)  # Leave one of the default 15 connections for health probes.


class Base(DeclarativeBase):
    """Declarative base for all RAKSHA models."""


def transaction_lock(db: Session, key: int | str) -> None:
    if db.get_bind().dialect.name == "postgresql":
        if isinstance(key, str):
            key = int.from_bytes(blake2b(key.encode(), digest_size=8).digest(), "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


async def get_db() -> AsyncIterator[Session]:
    """FastAPI dependency yielding a request-scoped session."""
    async with request_slots:
        db = SessionLocal()
        try:
            yield db
        finally:
            await to_thread.run_sync(db.close)
