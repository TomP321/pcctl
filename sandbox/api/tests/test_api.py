"""Exercise authentication, key publication, administration and streaming."""

import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, select

from sandboxapi.app import create_app
from sandboxapi.configuration import Settings
from sandboxapi.context import Context
from sandboxapi.keys_sync import initialize, sync_keys
from sandboxapi.models.api_key import ApiKey
from sandboxapi.models.audit import Audit
from sandboxapi.models.user import LoginSession, User
from sandboxapi.security.passwords import hash_password, verify_password

CSRF = {"X-Requested-With": "sandbox-admin"}
ORIGIN = {"Origin": "https://testserver"}


def local_sockets() -> bool:
    """Check whether the test runner permits the local TestClient wakeup socket."""
    try:
        first, second = socket.socketpair()
        with first, second:
            first.send(b"x")
            return second.recv(1) == b"x"
    except OSError:
        return False


@unittest.skipUnless(local_sockets(), "local socketpair unavailable")
class ApiTest(unittest.TestCase):
    """Run the service with a SQLite database and simulated monitor."""

    def setUp(self) -> None:
        """Create a disposable deployment and client."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.config = Settings(
            "sqlite://",
            "fixture-secret",
            root / "password",
            root / "legacy",
            root / "gateway",
            root / "nginx/map",
        )
        self.config.admin_password.write_text("fixture-password")
        self.config.legacy_keys.write_text("legacy:sbx_fixture_12345678901234567890\n")
        self.requests: list[httpx.Request] = []

        def monitor(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if request.url.path.endswith("video"):
                return httpx.Response(
                    206,
                    content=b"video",
                    headers={
                        "content-range": "bytes 1-5/6",
                        "accept-ranges": "bytes",
                        "content-type": "video/mp4",
                        "content-disposition": "inline",
                    },
                )
            return httpx.Response(200, json=[])

        self.app = create_app(self.config, httpx.MockTransport(monitor))
        self.state: Context = self.app.state.context
        SQLModel.metadata.create_all(self.state.db.engine)
        self.client = self.enterContext(TestClient(self.app, base_url="https://testserver"))

    def login(self, password: str = "fixture-password") -> httpx.Response:
        """Submit credentials."""
        return self.client.post("/api/auth/login", json={"username": "admin", "password": password})

    def test_password_and_session(self) -> None:
        """Hash credentials and revoke the signed cookie on logout."""
        hashed = hash_password("a password")
        self.assertNotIn("a password", hashed)
        self.assertTrue(verify_password("a password", hashed))
        self.assertFalse(verify_password("wrong", hashed))
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        response = self.login()
        self.assertEqual(response.status_code, 200)
        for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
            self.assertIn(attribute, response.headers["set-cookie"])
        self.assertEqual(self.client.get("/api/auth/me").json(), {"username": "admin"})
        self.assertEqual(self.client.get("/api/docs").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout", headers=CSRF).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        with self.state.db.session() as session:
            self.assertEqual([item.action for item in session.exec(select(Audit))][-2:], ["login", "logout"])

    def test_lockout_and_disabled(self) -> None:
        """Limit credential failures and reject a disabled user."""
        with patch("sandboxapi.security.sessions.verify_password", return_value=False):
            for unused_index in range(10):
                self.assertEqual(self.login("bad").status_code, 401)
        self.assertEqual(self.login().status_code, 401)
        with self.state.db.session() as session:
            from sandboxapi.models.user import LoginAttempt

            attempt = session.get(LoginAttempt, "admin")
            assert attempt is not None
            attempt.until = 0
            session.commit()
        self.assertEqual(self.login().status_code, 200)
        with self.state.db.session() as session:
            user = session.exec(select(User)).one()
            user.enabled = False
            session.commit()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.login().status_code, 401)

    def test_expiry(self) -> None:
        """Reject an expired server session."""
        self.login()
        with self.state.db.session() as session:
            login = session.exec(select(LoginSession)).one()
            login.expires = 0
            session.commit()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_scope_and_proxy(self) -> None:
        """Authorize API keys and pass range and download headers."""
        legacy = "sbx_fixture_12345678901234567890"
        self.assertEqual(self.client.get("/api/v1/sessions", headers={"X-API-Key": legacy}).status_code, 403)
        with self.state.db.session() as session:
            key = session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one()
            key.scopes = ["api"]
            session.commit()
        for headers in ({"X-API-Key": legacy}, {"Authorization": f"Bearer {legacy}"}):
            self.assertEqual(self.client.get("/api/v1/sessions", headers=headers).status_code, 200)
        with self.state.db.session() as session:
            key = session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one()
            self.assertIsNotNone(key.last_used)
            key.allowed_ips = ["192.0.2.0/24"]
            session.commit()
        self.assertEqual(self.client.get("/api/v1/sessions", headers={"X-API-Key": legacy}).status_code, 403)
        with self.state.db.session() as session:
            key = session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one()
            key.enabled = False
            session.commit()
        self.assertEqual(self.client.get("/api/v1/sessions", headers={"X-API-Key": legacy}).status_code, 401)
        self.login()
        response = self.client.get("/api/monitor/video", headers={"Range": "bytes=1-5"})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b"video")
        self.assertEqual(response.headers["content-range"], "bytes 1-5/6")
        self.assertEqual(self.requests[-1].headers["range"], "bytes=1-5")
        self.assertEqual(self.client.delete("/api/monitor/sessions/fixture").status_code, 403)
        self.assertEqual(self.client.delete("/api/monitor/sessions/fixture", headers=CSRF).status_code, 200)
        with self.state.db.session() as session:
            self.assertIn("session.deleted", [item.action for item in session.exec(select(Audit))])

    def test_sync_and_import(self) -> None:
        """Publish only enabled MCP keys and never reimport revoked keys."""
        with self.state.db.session() as session:
            self.assertIn("legacy:sha256:", self.config.gateway_keys.read_text())
            self.assertNotIn("sbx_fixture", self.config.gateway_keys.read_text())
            before = self.config.gateway_keys.stat().st_mtime_ns
            self.assertFalse(sync_keys(self.config, session))
            self.assertEqual(self.config.gateway_keys.stat().st_mtime_ns, before)
            key = session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one()
            session.delete(key)
            session.commit()
            initialize(self.config, session)
            self.assertNotIn("legacy", self.config.gateway_keys.read_text())
            self.assertNotIn("legacy", self.config.nginx_keys.read_text())
            session.add(
                ApiKey(name="api-only", value="sbx_api_12345678901234567890", scopes=["api"], created=int(time.time()))
            )
            session.commit()
            self.assertFalse(sync_keys(self.config, session))

    def test_admin_views(self) -> None:
        """Create keys and users through the actual admin forms."""
        signed_in = self.client.post(
            "/api/admin/login",
            data={"username": "admin", "password": "fixture-password"},
            headers=ORIGIN,
            follow_redirects=False,
        )
        self.assertEqual(signed_in.status_code, 303)
        self.assertEqual(self.client.get("/api/auth/me").json(), {"username": "admin"})
        response = self.client.get("/api/admin/api-key/list")
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(
            "/api/admin/api-key/create",
            data={
                "name": "client",
                "enabled": "y",
                "allowed_ips": '["192.0.2.0/24"]',
                "scopes": '["mcp"]',
                "save": "Save",
            },
            headers=ORIGIN,
        )
        self.assertEqual(response.status_code, 200, response.text)
        with self.state.db.session() as session:
            key = session.exec(select(ApiKey).where(ApiKey.name == "client")).one()
            value = key.value
        self.assertIn(value, response.text)
        self.assertNotIn(value, self.client.get("/api/admin/api-key/list").text)
        response = self.client.post(
            "/api/admin/user/create",
            data={"username": "viewer", "password_hash": "fixture-viewer", "enabled": "y", "save": "Save"},
            headers=ORIGIN,
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302, response.text)
        with self.state.db.session() as session:
            user = session.exec(select(User).where(User.username == "viewer")).one()
            self.assertTrue(verify_password("fixture-viewer", user.password_hash))
