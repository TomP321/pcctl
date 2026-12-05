"""Exercise price endpoint handlers and their session dependency without local sockets."""

import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlmodel import SQLModel, select

from sandboxapi.app import create_app
from sandboxapi.configuration import Settings
from sandboxapi.context import Context
from sandboxapi.errors import AdminError
from sandboxapi.models.audit import Audit
from sandboxapi.models.user import User
from sandboxapi.routers.admin.prices import router
from sandboxapi.security.passwords import hash_password
from sandboxapi.security.sessions import COOKIE, authenticate, require_admin


class PriceRoutesTest(unittest.TestCase):
    def test_handlers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.json"
            source.write_bytes(Path(__file__).with_name("litellm-prices.json").read_bytes())
            config = Settings(
                "sqlite://",
                "fixture-secret",
                root / "password",
                root / "legacy",
                root / "gateway",
                root / "map",
                prices=root / "prices.json",
                prices_source=str(source),
            )
            config.prices.write_text('{"gpt-6.1-terra":{"input":2,"output":5},"custom":{"input":1,"output":2}}')
            app = create_app(config)
            state: Context = app.state.context
            self.addCleanup(state.db.engine.dispose)
            SQLModel.metadata.create_all(state.db.engine)
            with state.db.session() as session:
                session.add(User(username="admin", password_hash=hash_password("fixture-password"), created=0))
                session.commit()
            token = authenticate(state, "admin", "fixture-password", "")
            assert token is not None

            def request(method, *, signed=True, csrf=True):
                headers = []
                if signed:
                    headers.append((b"cookie", f"{COOKIE}={token}".encode()))
                if csrf:
                    headers.append((b"x-requested-with", b"sandbox-admin"))
                return Request({"type": "http", "app": app, "method": method, "headers": headers})

            routes = router().routes
            get_prices, post_prices = (route.endpoint for route in routes)
            for incoming, status in ((request("GET", signed=False), 401), (request("POST", csrf=False), 403)):
                with self.assertRaises(HTTPException) as error:
                    require_admin(incoming)
                self.assertEqual(error.exception.status_code, status)
            incoming = request("GET")
            require_admin(incoming)
            listing = get_prices(incoming)
            self.assertEqual([model["model"] for model in listing["models"]], ["custom", "gpt-6.1-terra"])
            self.assertIsNone(listing["models"][0]["cache_read"])
            incoming = request("POST")
            user = require_admin(incoming)
            report = jsonable_encoder(post_prices(incoming, user))
            self.assertEqual(report["changed_models"][0]["fields"]["input"], [2, 1])
            self.assertEqual(report["kept"], ["custom"])
            self.assertTrue(report["changed"])
            self.assertEqual(get_prices(request("GET"))["updated"], report["updated"])
            before = config.prices.read_bytes()
            source.write_text("invalid")
            with self.assertRaises(AdminError) as error:
                post_prices(incoming, user)
            self.assertEqual(error.exception.status, 502)
            self.assertEqual(config.prices.read_bytes(), before)
            with state.db.session() as session:
                events = session.exec(select(Audit).where(Audit.action == "prices.updated")).all()
                self.assertEqual(len(events), 2)
                self.assertEqual(events[0].target, "2 added, 1 changed, 1 kept")
                self.assertEqual(events[0].user, "admin")
                self.assertIn("Failed:", events[1].target)
