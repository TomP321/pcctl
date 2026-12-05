"""Exercise the manage commands against a SQLite file."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from sqlmodel import SQLModel, select

from sandboxapi import manage
from sandboxapi.configuration import Settings
from sandboxapi.database import database
from sandboxapi.models import load_models
from sandboxapi.models.api_key import ApiKey, KeyType
from sandboxapi.models.audit import Audit
from sandboxapi.models.user import User
from sandboxapi.security.passwords import hash_password, verify_password


class ManageTest(unittest.TestCase):
    """Run each command as the api container's manage role would."""

    def setUp(self) -> None:
        """Create a database with the admin user."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.config = Settings(
            f"sqlite:///{root / 'db'}",
            "secret",
            root / "password",
            root / "legacy",
            root / "gateway",
            root / "map",
            prices=root / "prices.json",
            prices_source=str(Path(__file__).with_name("litellm-prices.json")),
        )
        load_models()
        self.db = database(self.config)
        self.addCleanup(self.db.engine.dispose)
        SQLModel.metadata.create_all(self.db.engine)
        with self.db.session() as session:
            session.add(User(username="admin", password_hash=hash_password("admin-password"), created=0))
            session.commit()

    def run_command(self, *arguments: str, stdin: str = "") -> tuple[int, str, str]:
        """Run manage with arguments and standard input."""
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["manage", *arguments]),
            patch("sys.stdin", io.StringIO(stdin)),
            patch("sandboxapi.manage.settings", return_value=self.config),
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            status = manage.main()
        return status, output.getvalue(), errors.getvalue()

    def test_users(self) -> None:
        """Create, list, change and remove users, keeping one enabled."""
        self.assertEqual(self.run_command("user", "add", "viewer", "--password-stdin", stdin="viewer-password\n")[0], 0)
        status, output, unused_errors = self.run_command("user", "add", "other")
        self.assertEqual(status, 0)
        self.assertIn("Password: ", output)
        self.assertEqual(self.run_command("user", "add", "weak", "--password-stdin", stdin="short")[0], 1)
        self.assertIn("viewer", self.run_command("user", "list")[1])
        self.run_command("user", "password", "viewer", "--password-stdin", stdin="another-password")
        with self.db.session() as session:
            viewer = session.exec(select(User).where(User.username == "viewer")).one()
            self.assertTrue(verify_password("another-password", viewer.password_hash))
        for name in ("viewer", "other"):
            self.assertEqual(self.run_command("user", "remove", name)[0], 0)
        status, unused_output, errors = self.run_command("user", "disable", "admin")
        self.assertEqual((status, errors.strip()), (1, "sandboxapi: At least one enabled user must remain"))

    def test_keys(self) -> None:
        """Create keys of each type, disable and revoke them."""
        status, output, unused_errors = self.run_command("key", "add", "program", "--type", "api", "--ip", "192.0.2.7")
        self.assertEqual(status, 0)
        self.assertIn("API key 'program' (api):", output)
        self.assertEqual(self.run_command("key", "add", "program")[0], 1)
        self.assertEqual(self.run_command("key", "add", "client")[0], 0)
        self.assertIn("client:sha256:", self.config.gateway_keys.read_text())
        self.assertNotIn("program", self.config.gateway_keys.read_text())
        self.assertEqual(self.run_command("key", "add", "bad", "--ip", "nowhere")[0], 1)
        self.assertEqual(self.run_command("key", "disable", "client")[0], 0)
        self.assertNotIn("client", self.config.gateway_keys.read_text())
        listed = self.run_command("key", "list")[1]
        self.assertIn("(disabled)", listed)
        with self.db.session() as session:
            program = session.exec(select(ApiKey).where(ApiKey.name == "program")).one()
            self.assertEqual((program.type, program.allowed_ips), (KeyType.api, ["192.0.2.7/32"]))
        self.assertEqual(self.run_command("key", "revoke", "program")[0], 0)
        self.assertEqual(self.run_command("key", "revoke", "admin-ui")[0], 1)

    def test_prices(self) -> None:
        """Refresh a table through manage, with dry run and source override."""
        self.config.prices.write_text('{"custom":{"input":1,"output":2},"gpt-6.1-terra":{"input":2,"output":5}}')
        before = self.config.prices.read_bytes()
        status, output, errors = self.run_command("prices", "--dry-run", "--source", self.config.prices_source)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Kept custom", output)
        self.assertIn("input: 2 → 1.0", output)
        self.assertIn("2 added, 1 changed, 1 kept", output)
        self.assertEqual(self.config.prices.read_bytes(), before)
        self.assertEqual(self.run_command("prices")[0], 0)
        self.assertIn("Unchanged:", self.run_command("prices")[1])
        self.assertEqual(self.run_command("prices", "--source", str(self.config.prices.parent / "missing"))[0], 1)
        with self.db.session() as session:
            events = session.exec(select(Audit).where(Audit.action == "prices.updated")).all()
            self.assertEqual(len(events), 4)
            self.assertEqual(events[0].target, "Dry run: 2 added, 1 changed, 1 kept")
            self.assertEqual(events[1].target, "2 added, 1 changed, 1 kept")
            self.assertEqual(events[2].target, "0 added, 0 changed, 4 kept")
            self.assertIn("Failed:", events[3].target)
