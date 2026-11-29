"""Database connection and session management for PyLaunchpad."""

from typing import Generator, TypeVar
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from pylaunchpad.config import settings

# Engine configuration
connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=settings.DEBUG,
    hide_parameters=True,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


Row = TypeVar("Row")


def insert_or_existing(db: Session, row: Row, lookup: Query) -> Row:
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = lookup.one_or_none()
        if existing is None:
            raise
        return existing
    return row


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all registered database tables."""
    Base.metadata.create_all(bind=engine)
