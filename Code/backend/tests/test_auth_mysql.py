import asyncio
import hashlib
import os
import secrets
from contextlib import AsyncExitStack
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.cli import create_platform_account, migrate
from app.database import Database
from app.main import create_app
from app.routes.auth import COOKIE


TEST_URL = os.getenv("HUAMEI_TEST_MYSQL_URL")
ORIGIN = "http://127.0.0.1:5173"


@skipUnless(TEST_URL, "设置 HUAMEI_TEST_MYSQL_URL 以在专用 MySQL 测试库执行")
class AuthMySQLTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database = Database(TEST_URL)
        migrate(cls.database)

    async def asyncSetUp(self) -> None:
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": TEST_URL,
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": ORIGIN,
        }):
            self.app = create_app()
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.username = "test-" + secrets.token_hex(8)
        self.password = secrets.token_urlsafe(24)
        create_platform_account(self.database, self.username, "测试账号", self.password)

    async def client(self) -> AsyncClient:
        return await self.stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=self.app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": ORIGIN, "User-Agent": "Huamei integration client"},
        ))

    async def login(self, client: AsyncClient, username: str | None = None):
        return await client.post("/auth/platform/login", json={
            "username": " " + (username or self.username).upper() + " ",
            "password": self.password,
        })

    async def reauth_proof(
        self, client: AsyncClient, action: str, resource_type: str, resource_id: str,
    ) -> str:
        challenge = await client.post("/auth/reauth/challenges", json={
            "surface": "platform", "action": action, "resourceType": resource_type,
            "resourceId": resource_id,
        })
        self.assertEqual(challenge.status_code, 201, challenge.text)
        verified = await client.post(
            f'/auth/reauth/challenges/{challenge.json()["id"]}/verify',
            json={"challengeId": challenge.json()["id"], "password": self.password},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        return verified.json()["proof"]

    async def test_origin_json_validation_and_secure_cookie(self) -> None:
        client = await self.client()
        path = "/auth/platform/login"
        response = await client.post(path, content=b"{", headers={"Origin": "https://other.example"})
        self.assertEqual((response.status_code, response.json()["code"]), (403, "FORBIDDEN_ORIGIN"))
        response = await client.post(path, content=b"{}")
        self.assertEqual((response.status_code, response.json()["code"]), (415, "UNSUPPORTED_MEDIA_TYPE"))
        response = await client.post(path, json={"username": "?", "password": self.password})
        self.assertEqual((response.status_code, response.json()["code"]), (422, "VALIDATION_ERROR"))
        self.assertNotIn(self.password, response.text)
        self.app.state.settings.auth_cookie_secure = True
        response = await self.login(client)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["Set-Cookie"]
        for flag in ("HttpOnly", "SameSite=strict", "Secure"):
            self.assertIn(flag, cookie)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    async def test_device_revocation_does_not_leak_other_accounts(self) -> None:
        first, second, other = [await self.client() for _ in range(3)]
        owner = (await self.login(first)).json()["account"]
        await self.login(second)
        other_name = self.username + "-other"
        create_platform_account(self.database, other_name, "另一账号", self.password)
        await self.login(other, other_name)
        other_id = (await other.get("/auth/sessions")).json()["items"][0]["id"]
        second_id = next(
            row["id"] for row in (await first.get("/auth/sessions")).json()["items"] if not row["current"]
        )
        proof = await self.reauth_proof(
            first, "platform.session.revoke", "platform_session", other_id,
        )
        response = await first.post(
            f"/auth/sessions/{other_id}/revoke", json={"reason": "越权校验"},
            headers={"X-Reauth-Proof": proof},
        )
        self.assertEqual((response.status_code, response.json()["code"]), (404, "SESSION_NOT_FOUND"))
        self.assertEqual((await other.get("/auth/me")).status_code, 200)
        for _ in range(2):
            proof = await self.reauth_proof(
                first, "platform.session.revoke", "platform_session", second_id,
            )
            response = await first.post(
                f"/auth/sessions/{second_id}/revoke", json={"reason": "离线设备"},
                headers={"X-Reauth-Proof": proof},
            )
            self.assertEqual(response.status_code, 204)
        response = await second.get("/auth/me")
        self.assertEqual((response.status_code, response.json()["code"]), (401, "UNAUTHENTICATED"))
        sessions = (await first.get("/auth/sessions")).json()["items"]
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0]["current"])
        self.assertTrue(sessions[0]["createdAt"].endswith("Z"))
        proof = await self.reauth_proof(
            first, "platform.session.revoke", "platform_session", sessions[0]["id"],
        )
        response = await first.post(
            f'/auth/sessions/{sessions[0]["id"]}/revoke', json={"reason": "当前设备"},
            headers={"X-Reauth-Proof": proof},
        )
        self.assertEqual(response.status_code, 204)
        self.assertNotIn(COOKIE, first.cookies)
        self.assertEqual((await first.post("/auth/logout", json={})).status_code, 204)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT outcome, reason FROM platform_audit_events "
                "WHERE actor_account_id = %s AND action = 'revoke' ORDER BY id",
                (owner["id"],),
            )
            self.assertEqual([(row["outcome"], row["reason"]) for row in cursor.fetchall()],
                             [("success", "离线设备"), ("success", "当前设备")])
            cursor.execute(
                "SELECT outcome, reason, action, target_type, target_id FROM audit_events "
                "WHERE actor_account_id = %s AND action = 'platform.session.revoke' "
                "ORDER BY id DESC LIMIT 1",
                (owner["id"],),
            )
            denied = cursor.fetchone()
            self.assertEqual(
                (denied["outcome"], denied["reason"], denied["target_type"], denied["target_id"]),
                ("denied", "SESSION_NOT_FOUND", "platform_session", other_id),
            )

    async def test_login_limit_is_serialized_and_does_not_disclose_account(self) -> None:
        for username in (self.username, self.username + "-unknown"):
            client = await self.client()
            attempts = await asyncio.gather(*(
                client.post("/auth/platform/login", json={"username": username, "password": "错误密码"})
                for _ in range(6)
            ))
            self.assertCountEqual(
                [(response.status_code, response.json()["code"]) for response in attempts],
                [(401, "INVALID_CREDENTIALS")] * 5 + [(429, "LOGIN_RATE_LIMITED")],
            )
            restricted = next(response for response in attempts if response.status_code == 429)
            self.assertGreater(int(restricted.headers["Retry-After"]), 0)

    async def test_session_expirations_and_logout(self) -> None:
        modes = [
            "last_seen_at = UTC_TIMESTAMP(6) - INTERVAL 31 MINUTE",
            "expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND",
        ]
        for mode in modes:
            client = await self.client()
            await self.login(client)
            token = client.cookies[COOKIE]
            with self.database.transaction() as connection, connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE platform_sessions SET " + mode + " WHERE token_hash = %s",
                    (hashlib.sha256(token.encode()).digest(),),
                )
            self.assertEqual((await client.get("/auth/me")).status_code, 401)
        client = await self.client()
        await self.login(client)
        replay = await self.client()
        replay.cookies.set(COOKIE, client.cookies[COOKIE])
        self.assertEqual((await client.post("/auth/logout", json={})).status_code, 204)
        self.assertEqual((await replay.get("/auth/me")).status_code, 401)
        await self.login(client)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute("UPDATE platform_accounts SET status = 'disabled' WHERE username = %s", (self.username,))
        self.assertEqual((await client.get("/auth/me")).status_code, 401)
        self.assertEqual((await self.login(client)).json()["code"], "INVALID_CREDENTIALS")
