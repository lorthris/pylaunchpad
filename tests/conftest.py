"""Pytest test fixtures and in-memory test database configuration."""

import os
import tempfile

import pytest
from typing import Generator
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

# The settings singleton validates when pylaunchpad.config is first imported, so the test
# configuration must be in place before that import, overriding the caller's shell.
os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = "test_secret_key_for_deterministic_testing_purposes"
os.environ["POLAR_WEBHOOK_SECRET"] = "whsec_testsecret1234567890abcdefghijklmnopqrstuvwxyz"

# Settings read .env from the working directory at that import; an empty one keeps a developer's .env out.
_working_directory = os.getcwd()
with tempfile.TemporaryDirectory() as _empty_directory:
    os.chdir(_empty_directory)
    try:
        import pylaunchpad.config  # noqa: E402,F401
    finally:
        os.chdir(_working_directory)

from pylaunchpad.database import Base, get_db  # noqa: E402
from pylaunchpad.app import app  # noqa: E402

# In-memory SQLite engine using StaticPool to share connection across threads
test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Create all database tables once for the test session."""
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated database session with rollback per test."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Provide a TestClient with database session dependency override."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
