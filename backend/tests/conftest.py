import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from app.core.config import settings
import app.db.session as session_module

# Isolate test database from development database
TEST_DB_URL = "postgresql+asyncpg://postgres:root@localhost:5432/relayn_test"
settings.DATABASE_URL = TEST_DB_URL
settings.AI_PROVIDER = "fixtures"
settings.RELAYN_ENV = "test"
settings.RELAYN_TIMEZONE = "Asia/Kolkata"
# Tests must not depend on the developer's own .env
settings.RELAYN_SESSION_SECRET = settings.RELAYN_SESSION_SECRET or "ab" * 32

# Rebind database engine and sessionmaker to test database
test_engine = create_async_engine(
    TEST_DB_URL,
    echo=False,
    pool_pre_ping=True,
)
session_module.engine = test_engine
session_module.async_session_factory.configure(bind=test_engine)


@pytest.fixture(autouse=True)
async def cleanup_db_connections():
    """Ensure async engine disposes connections per test."""
    yield
    await session_module.engine.dispose()


@pytest.fixture
async def empty_db():
    """Start from no records at all."""
    import app.models  # noqa: F401
    from app.db.base import Base

    async with session_module.async_session_factory() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(table.delete())
        await session.commit()
    yield


@pytest.fixture
async def client():
    """An API client that is signed in as the owner."""
    from httpx import ASGITransport, AsyncClient

    from app.auth.dependencies import require_authenticated_owner
    from app.main import app

    app.dependency_overrides[require_authenticated_owner] = lambda: {"authenticated": True, "csrf_token": "t"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.pop(require_authenticated_owner, None)
