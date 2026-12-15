"""Exercise authentication, key publication, the admin endpoints and streaming."""

import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, select

from sandboxapi.app import create_app
from sandboxapi.configuration import Settings
from sandboxapi.context import Context
from sandboxapi.keys_sync import initialize, sync_keys
from sandboxapi.models.api_key import ApiKey, KeyType
from sandboxapi.models.audit import Audit
from sandboxapi.models.user import LoginSession, User
from sandboxapi.pricing import read_source
from sandboxapi.security.passwords import hash_password, verify_password

CSRF = {"X-Requested-With": "sandbox-admin"}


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
            prices=root / "prices.json",
            prices_source=str(root / "source.json"),
        )
        self.config.prices.write_text('{"gpt-6.1-terra":{"input":2,"output":5},"custom":{"input":1,"output":2}}')
        Path(self.config.prices_source).write_bytes(Path(__file__).with_name("litellm-prices.json").read_bytes())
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
            key.type = KeyType.api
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
        name = "/api/monitor/sessions/fixture/name"
        self.assertEqual(self.client.put(name, json={"name": "Bank"}).status_code, 403)
        self.assertEqual(self.client.put(name, json={"name": "Bank"}, headers=CSRF).status_code, 200)
        self.assertEqual((self.requests[-1].method, self.requests[-1].read()), ("PUT", b'{"name":"Bank"}'))
        with self.state.db.session() as session:
            actions = [(item.action, item.target) for item in session.exec(select(Audit))]
        self.assertIn(("session.deleted", "sessions/fixture"), actions)
        self.assertIn(("session.renamed", "sessions/fixture/name"), actions)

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
                ApiKey(
                    name="api-only", value="sbx_api_12345678901234567890", type=KeyType.api, created=int(time.time())
                )
            )
            session.commit()
            self.assertFalse(sync_keys(self.config, session))

    def test_admin_keys(self) -> None:
        """Create, change and revoke keys from the admin, with the type as an enum."""
        self.assertEqual(self.client.get("/api/admin/keys").status_code, 401)
        self.login()
        listed = self.client.get("/api/admin/keys").json()
        self.assertEqual([key["name"] for key in listed], ["legacy"])
        self.assertEqual(listed[0]["type"], "mcp")
        self.assertNotIn("value", listed[0])
        body = {"name": "client", "type": "api", "allowed_ips": ["192.0.2.7"]}
        self.assertEqual(self.client.post("/api/admin/keys", json=body).status_code, 403)
        created = self.client.post("/api/admin/keys", json=body, headers=CSRF)
        self.assertEqual(created.status_code, 201, created.text)
        value = created.json()["value"]
        key = created.json()["key"]
        self.assertEqual((key["type"], key["allowed_ips"]), ("api", ["192.0.2.7/32"]))
        self.assertNotIn(value, self.client.get("/api/admin/keys").text)
        self.assertNotIn("client", self.config.gateway_keys.read_text())
        for wrong, status in (
            ({"name": "client", "type": "api"}, 409),
            ({"name": "admin-ui"}, 403),
            ({"name": "bad name"}, 422),
            ({"name": "other", "type": "root"}, 422),
            ({"name": "other", "allowed_ips": ["not-an-ip"]}, 422),
        ):
            self.assertEqual(self.client.post("/api/admin/keys", json=wrong, headers=CSRF).status_code, status, wrong)
        changed = self.client.patch(f"/api/admin/keys/{key['id']}", json={"type": "mcp"}, headers=CSRF)
        self.assertEqual(changed.json()["type"], "mcp")
        self.assertIn("client:sha256:", self.config.gateway_keys.read_text())
        self.client.patch(f"/api/admin/keys/{key['id']}", json={"enabled": False}, headers=CSRF)
        self.assertNotIn("client", self.config.gateway_keys.read_text())
        with self.state.db.session() as session:
            internal = session.exec(select(ApiKey).where(ApiKey.name == "admin-ui")).one()
        for method in ("patch", "delete"):
            response = self.client.request(method, f"/api/admin/keys/{internal.id}", json={}, headers=CSRF)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.delete(f"/api/admin/keys/{key['id']}", headers=CSRF).status_code, 204)
        self.assertEqual(self.client.get("/api/admin/keys").json()[-1]["name"], "legacy")
        actions = [row["action"] for row in self.client.get("/api/admin/audit").json()]
        self.assertEqual(actions[:4], ["key.revoked", "key.disabled", "key.type.mcp", "key.created"])

    def test_admin_users(self) -> None:
        """Create users, change passwords and keep one enabled user."""
        self.login()
        me = self.client.get("/api/admin/users").json()[0]
        weak = {"username": "viewer", "password": "short"}
        self.assertEqual(self.client.post("/api/admin/users", json=weak, headers=CSRF).status_code, 422)
        body = {"username": "viewer", "password": "viewer-password"}
        created = self.client.post("/api/admin/users", json=body, headers=CSRF)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertNotIn("password", created.text)
        self.assertEqual(self.client.post("/api/admin/users", json=body, headers=CSRF).status_code, 409)
        viewer = created.json()["id"]
        for change in ({"enabled": False}, {}):
            path = f"/api/admin/users/{me['id']}"
            response = (
                self.client.patch(path, json=change, headers=CSRF) if change else self.client.delete(path, headers=CSRF)
            )
            self.assertEqual(response.status_code, 409)
        other = TestClient(self.app, base_url="https://testserver")
        self.enterContext(other)
        other.post("/api/auth/login", json=body)
        self.assertEqual(other.get("/api/auth/me").status_code, 200)
        changed = self.client.patch(f"/api/admin/users/{viewer}", json={"password": "another-password"}, headers=CSRF)
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)
        own = self.client.patch(f"/api/admin/users/{me['id']}", json={"password": "admin-password-2"}, headers=CSRF)
        self.assertEqual(own.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/admin/users/{viewer}", headers=CSRF).status_code, 204)
        with self.state.db.session() as session:
            self.assertEqual([user.username for user in session.exec(select(User))], ["admin"])

    def test_prices(self) -> None:
        """Protect, list and update prices; reject contention and broken sources."""
        url = "/api/admin/prices"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.post(url, headers=CSRF).status_code, 401)
        self.login()
        listing = self.client.get(url).json()
        self.assertEqual(listing["updated"], None)
        self.assertEqual(listing["source"], self.config.prices_source)
        self.assertEqual([model["model"] for model in listing["models"]], ["custom", "gpt-6.1-terra"])
        self.assertIsNone(listing["models"][0]["cache_read"])
        self.assertEqual(self.client.post(url).status_code, 403)
        started, finish = threading.Event(), threading.Event()

        def delayed_source(source: str) -> dict:
            if source == self.config.prices_source:
                started.set()
                if not finish.wait(5):
                    raise RuntimeError("test did not release the refresh")
            return read_source(source)

        with patch("sandboxapi.pricing.read_source", side_effect=delayed_source), ThreadPoolExecutor() as pool:
            worker = pool.submit(self.client.post, url, headers=CSRF)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.client.get(url).json(), listing)
                self.assertEqual(self.client.post(url, headers=CSRF).status_code, 409)
            finally:
                finish.set()
            response = worker.result()
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertTrue(report["changed"])
        self.assertEqual(report["added"], ["claude-opus-5-5", "gpt-6.2-sol"])
        self.assertEqual(report["changed_models"][0]["fields"]["input"], [2, 1])
        self.assertEqual(report["kept"], ["custom"])
        self.assertEqual(self.client.get(url).json()["updated"], report["updated"])
        before = self.config.prices.read_bytes(), self.config.prices.stat().st_ino
        Path(self.config.prices_source).write_text("not JSON")
        self.assertEqual(self.client.post(url, headers=CSRF).status_code, 502)
        self.assertEqual((self.config.prices.read_bytes(), self.config.prices.stat().st_ino), before)
        with self.state.db.session() as session:
            events = session.exec(select(Audit).where(Audit.action == "prices.updated")).all()
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0].user, "admin")
            self.assertEqual(events[0].target, "2 added, 1 changed, 1 kept")
            self.assertIn("Failed:", events[1].target)
