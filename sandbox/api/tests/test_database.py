"""Test database and stream behavior without a TestClient portal."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlmodel import SQLModel, select

from sandboxapi.app import create_app
from sandboxapi.configuration import Settings
from sandboxapi.context import Context
from sandboxapi.keys_sync import initialize, sync_keys
from sandboxapi.models.api_key import ApiKey, KeyType
from sandboxapi.models.audit import Audit
from sandboxapi.models.user import User
from sandboxapi.security.passwords import hash_password, verify_password


class DatabaseTest(unittest.TestCase):
    """Test authentication and key publication without an ASGI portal."""

    def test_database_and_publication(self) -> None:
        """Import credentials once, issue a session and publish changes atomically."""
        from sandboxapi.database import database
        from sandboxapi.security.sessions import authenticate, session_id

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Settings("sqlite://", "secret", root / "password", root / "legacy", root / "gateway", root / "map")
            config.admin_password.write_text("fixture-password")
            config.legacy_keys.write_text("legacy:sbx_fixture_12345678901234567890\n")
            db = database(config)
            SQLModel.metadata.create_all(db.engine)
            state = Context(config, db, hash_password("invalid"))
            with db.session() as session:
                initialize(config, session)
                user = session.exec(select(User)).one()
                self.assertTrue(verify_password("fixture-password", user.password_hash))
                self.assertFalse(verify_password("wrong", user.password_hash))
                self.assertIn("legacy:sha256:", config.gateway_keys.read_text())
                before = config.gateway_keys.stat().st_mtime_ns
                self.assertFalse(sync_keys(config, session))
                self.assertEqual(config.gateway_keys.stat().st_mtime_ns, before)
                key = session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one()
                key.type = KeyType.api
                session.commit()
                self.assertTrue(sync_keys(config, session))
                self.assertNotIn("legacy", config.gateway_keys.read_text())
                session.delete(key)
                session.commit()
                initialize(config, session)
                self.assertNotIn("legacy", config.nginx_keys.read_text())
            token = authenticate(state, "admin", "fixture-password", "127.0.0.1")
            self.assertIsNotNone(session_id(state, token))
            self.assertIsNone(session_id(state, "invalid"))
            with patch("sandboxapi.security.sessions.verify_password", return_value=False):
                for unused_index in range(10):
                    self.assertIsNone(authenticate(state, "admin", "bad", "127.0.0.1"))
            self.assertIsNone(authenticate(state, "admin", "fixture-password", "127.0.0.1"))
            db.engine.dispose()

    def test_direct_request_dependencies_and_operations(self) -> None:
        """Exercise the key and user operations and monitor forwarding without a TestClient portal."""
        import asyncio

        from fastapi import HTTPException, Request
        from fastapi.security import HTTPAuthorizationCredentials

        from sandboxapi.accounts import create_user
        from sandboxapi.credentials import KeyChanges, change_key, create_key, find_key, revoke_key
        from sandboxapi.monitor_proxy import proxy
        from sandboxapi.security.api_keys import require_key
        from sandboxapi.security.sessions import COOKIE, authenticate, current_user, logout

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Settings("sqlite://", "secret", root / "password", root / "legacy", root / "gateway", root / "map")
            config.admin_password.write_text("fixture-password")
            app = create_app(config)
            state: Context = app.state.context
            SQLModel.metadata.create_all(state.db.engine)
            with state.db.session() as session:
                initialize(config, session)
            token = authenticate(state, "admin", "fixture-password", "127.0.0.1")
            request = Request(
                {
                    "type": "http",
                    "app": app,
                    "headers": [(b"cookie", f"{COOKIE}={token}".encode()), (b"range", b"bytes=0-4")],
                    "method": "GET",
                    "path": "/api/monitor/video",
                    "query_string": b"",
                    "client": ("127.0.0.1", 1234),
                }
            )
            self.assertEqual(current_user(request).username, "admin")

            async def exercise() -> None:
                with state.db.session() as session:
                    key = create_key(config, session, "client", KeyType.api, ["127.0.0.1"], "admin", "")
                check = require_key(KeyType.api)
                self.assertEqual(check(request, key.value, None).name, "client")
                self.assertEqual(
                    check(request, None, HTTPAuthorizationCredentials(scheme="Bearer", credentials=key.value)).name,
                    "client",
                )
                with state.db.session() as session:
                    key = change_key(
                        config,
                        session,
                        find_key(session, key.id),
                        KeyChanges(allowed_ips=["192.0.2.0/24"]),
                        "admin",
                        "",
                    )
                with self.assertRaises(HTTPException) as denied:
                    check(request, key.value, None)
                self.assertEqual(denied.exception.status_code, 403)
                with state.db.session() as session:
                    key = change_key(
                        config,
                        session,
                        find_key(session, key.id),
                        KeyChanges(enabled=False, allowed_ips=[]),
                        "admin",
                        "",
                    )
                with self.assertRaises(HTTPException) as denied:
                    check(request, key.value, None)
                self.assertEqual(denied.exception.status_code, 401)
                with state.db.session() as session:
                    revoke_key(config, session, find_key(session, key.id), "admin", "")
                    user = create_user(session, "viewer", "viewer-password", "admin", "")
                self.assertTrue(verify_password("viewer-password", user.password_hash))

                class VideoStream(httpx.AsyncByteStream):
                    """A mock upstream body split across two chunks."""

                    async def __aiter__(self):
                        yield b"vi"
                        yield b"deo"

                    async def aclose(self):
                        self.closed = True

                stream = VideoStream()

                def upstream(message: httpx.Request) -> httpx.Response:
                    self.assertEqual(message.headers["range"], "bytes=0-4")
                    return httpx.Response(
                        206,
                        stream=stream,
                        headers={"content-range": "bytes 0-4/5", "content-type": "video/mp4", "content-length": "5"},
                    )

                async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
                    app.state.monitor = client
                    response = await proxy(request, "video", "admin")
                    self.assertEqual(response.status_code, 206)
                    self.assertEqual(response.headers["content-range"], "bytes 0-4/5")
                    self.assertEqual([chunk async for chunk in response.body_iterator], [b"vi", b"deo"])
                    self.assertTrue(stream.closed)

            asyncio.run(exercise())
            self.assertIn("APIKeyHeader", app.openapi()["components"]["securitySchemes"])
            self.assertIn("HTTPBearer", app.openapi()["components"]["securitySchemes"])
            logout(request)
            with self.assertRaises(HTTPException):
                current_user(request)
            with state.db.session() as session:
                actions = [item.action for item in session.exec(select(Audit))]
                for action in ("login", "logout", "key.created", "key.disabled", "key.revoked", "user.created"):
                    self.assertIn(action, actions)
            state.db.engine.dispose()

    def test_migration_and_digest_import(self) -> None:
        """Apply the Alembic revisions, turn scopes into a type, and recover existing gateway digests."""
        import hashlib

        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import create_engine, inspect, text

        from sandboxapi.migrations.versions import initial, key_type

        engine = create_engine("sqlite://")
        with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            initial.upgrade()
            for name, scopes in (("both", '["api", "mcp"]'), ("program", '["api"]')):
                connection.execute(
                    text(
                        "INSERT INTO api_key (name, value, enabled, allowed_ips, scopes, created)"
                        " VALUES (:name, :name, 1, '[]', :scopes, 0)"
                    ),
                    {"name": name, "scopes": scopes},
                )
            key_type.upgrade()
            self.assertEqual(set(inspect(connection).get_table_names()), set(SQLModel.metadata.tables))
            rows = connection.execute(text("SELECT name, type FROM api_key ORDER BY name")).all()
            self.assertEqual([tuple(row) for row in rows], [("both", "mcp"), ("program", "api")])
            key_type.downgrade()
            rows = connection.execute(text("SELECT name, scopes FROM api_key ORDER BY name")).all()
            self.assertEqual([tuple(row) for row in rows], [("both", '["mcp"]'), ("program", '["api"]')])
            initial.downgrade()
            self.assertFalse(inspect(connection).get_table_names())
        engine.dispose()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Settings("sqlite://", "secret", root / "password", root / "legacy", root / "gateway", root / "map")
            value = "sbx_fixture_12345678901234567890"
            digest = hashlib.sha256(value.encode()).hexdigest()
            config.gateway_keys.write_text(f"legacy:sha256:{digest}\n")
            config.nginx_keys.write_text(f'"{value}" "legacy";\n')
            config.admin_password.write_text("fixture-password")
            state: Context = create_app(config).state.context
            SQLModel.metadata.create_all(state.db.engine)
            with state.db.session() as session:
                initialize(config, session)
                self.assertEqual(session.exec(select(ApiKey).where(ApiKey.name == "legacy")).one().value, value)
            state.db.engine.dispose()
