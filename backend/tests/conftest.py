
from pathlib import Path
import sys

import pytest

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

# Make the src-layout application importable during tests.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = BACKEND_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from twiggy_genie.db.session import engine, get_db
from twiggy_genie.main import app


@pytest.fixture
def db_connection():
    """
    Give each test an outer PostgreSQL transaction.

    Application-level commits are handled through nested savepoints.
    Rolling back the outer transaction removes all test changes.
    Existing catalogue records remain untouched.
    """

    with engine.connect() as connection:
        transaction = connection.begin()

        try:
            yield connection
        finally:
            if transaction.is_active:
                transaction.rollback()


@pytest.fixture(scope="session")
def test_client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client(db_connection, test_client):
    """
    Use the isolated database connection for all API dependencies
    called by this test's FastAPI requests.
    """

    TestSessionLocal = sessionmaker(
        bind=db_connection,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )

    def override_get_db():
        with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def db_session(db_connection):
    """
    Provide a SQLAlchemy session bound to the test's outer transaction.

    Service tests can flush changes without permanently modifying
    the PostgreSQL database.
    """

    TestSessionLocal = sessionmaker(
        bind=db_connection,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )

    with TestSessionLocal() as session:
        yield session