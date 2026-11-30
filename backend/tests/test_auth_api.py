import pytest
from httpx import ASGITransport, AsyncClient
from app.core.config import settings
from app.main import app


@pytest.mark.asyncio
async def test_auth_flow_endpoints():
    from app.db.session import async_session_factory
    from app.models.auth import AuthAttempt

    # Clear rate-limiting records before test
    async with async_session_factory() as session:
        await session.execute(AuthAttempt.__table__.delete())
        await session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Check unauthenticated me
        res = await client.get("/api/auth/me")
        assert res.status_code == 200
        assert res.json()["authenticated"] is False

        # 2. Login with wrong password
        res = await client.post("/api/auth/login", json={"password": "wrong_password_123"})
        assert res.status_code == 401
        assert "Invalid master password" in res.json()["detail"]

        # 3. Direct access to /api/auth/logout without cookie fails
        res = await client.post("/api/auth/logout")
        assert res.status_code == 401

        # 4. Login accepts keep_signed_in flag and honors 24h vs 30d TTL
        from app.auth.security import ph

        original_hash = settings.RELAYN_PASSWORD_HASH
        settings.RELAYN_PASSWORD_HASH = ph.hash("valid_test_password_123")
        try:
            res_default = await client.post(
                "/api/auth/login",
                json={"password": "valid_test_password_123", "keep_signed_in": False},
            )
            assert res_default.status_code == 200
            assert "Max-Age=86400" in res_default.headers.get("set-cookie", "")

            res_long = await client.post(
                "/api/auth/login",
                json={"password": "valid_test_password_123", "keep_signed_in": True},
            )
            assert res_long.status_code == 200
            assert f"Max-Age={86400 * 30}" in res_long.headers.get("set-cookie", "")
        finally:
            settings.RELAYN_PASSWORD_HASH = original_hash
