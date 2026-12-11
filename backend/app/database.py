"""Synchronous SQLAlchemy 2.x engine/session (decision D1). Do not mix in async."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

REQUIRED_EXTENSIONS = ("postgis", "btree_gist")


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with _session_factory()() as session:
        yield session


def check_readiness(session: Session) -> dict[str, object]:
    """Report DB reachability and required extensions. Never silently weaken integrity."""
    session.execute(text("SELECT 1"))
    rows = session.execute(
        text("SELECT extname FROM pg_extension WHERE extname = ANY(:names)"),
        {"names": list(REQUIRED_EXTENSIONS)},
    ).scalars()
    installed = set(rows)
    missing = [e for e in REQUIRED_EXTENSIONS if e not in installed]
    return {"database": True, "missing_extensions": missing, "ready": not missing}
