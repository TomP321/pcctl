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
            accounts=root / "accounts",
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

    def test_accounts(self) -> None:
        """Set a key from standard input, clear it, and refuse what the admin would refuse."""
        key = "sk-ant-api03-" + "m" * 30
        status, output, errors = self.run_command(
            "accounts",
            "set",
            "--agent",
            "claude",
            "--login",
            "api-key",
            "--secret",
            "anthropic_api_key=-",
            stdin=key + "\n",
        )
        self.assertEqual((status, output, errors), (0, "Changed: claude.login, claude.anthropic_api_key\n", ""))
        self.assertEqual((self.config.accounts / "anthropic_api_key").read_text().strip(), key)
        status, output, unused_errors = self.run_command("accounts", "show")
        self.assertEqual(status, 0)
        self.assertNotIn(key, output)
        self.assertIn("claude: api-key, model claude-opus-5-5, effort default", output)
        self.assertIn("  anthropic_api_key: set (…mmmm)", output)
        status, output, unused_errors = self.run_command(
            "accounts", "set", "--autonomous", "off", "--agent", "codex", "--effort", "high"
        )
        self.assertEqual(output, "Changed: autonomous, codex.effort\n")
        status, output, unused_errors = self.run_command(
            "accounts", "set", "--agent", "claude", "--login", "none", "--secret", "anthropic_api_key="
        )
        self.assertEqual(output, "Changed: claude.login, claude.anthropic_api_key\n")
        self.assertFalse((self.config.accounts / "anthropic_api_key").exists())
        for arguments, message in (
            (("--login", "api-key"), "sandboxapi: --login, --model, --effort and --secret need --agent"),
            (
                ("--agent", "claude", "--login", "api-key"),
                "sandboxapi: Claude Code: the API key login needs an Anthropic API key.",
            ),
            (
                ("--agent", "claude", "--secret", "anthropic_api_key=sk-inline"),
                "sandboxapi: secrets are read from standard input",
            ),
        ):
            with self.subTest(arguments=arguments):
                status, unused_output, errors = self.run_command("accounts", "set", *arguments)
                self.assertEqual(status, 1)
                self.assertTrue(errors.startswith(message), errors)
        with self.db.session() as session:
            events = session.exec(select(Audit).where(Audit.action == "accounts.updated")).all()
            self.assertEqual([event.target for event in events][-1], "claude.login, claude.anthropic_api_key")
            self.assertTrue(all(key not in event.target for event in events))

    def test_accounts_of_opencode(self) -> None:
        """Set the endpoint, its key from standard input, and refuse what does not belong to the agent."""
        endpoint = ("--base-url", "http://endpoint.example/v1", "--model", "fixture-model", "--context", "65536")
        status, output, errors = self.run_command(
            "accounts",
            "set",
            "--agent",
            "opencode",
            "--login",
            "endpoint",
            *endpoint,
            "--secret",
            "opencode_endpoint_key=-",
            stdin="fixture-endpoint-key\n",
        )
        changed = "opencode.login, opencode.model, opencode.base_url, opencode.context, opencode.opencode_endpoint_key"
        self.assertEqual((status, output, errors), (0, f"Changed: {changed}\n", ""))
        status, output, unused_errors = self.run_command("accounts", "show")
        self.assertNotIn("fixture-endpoint-key", output)
        stored = "model fixture-model, effort default, base URL http://endpoint.example/v1, context 65536"
        self.assertIn(f"opencode: endpoint, {stored}\n", output)
        self.assertIn("  opencode_endpoint_key: set (…-key)", output)
        self.assertIn("codex: none, model gpt-6.2-sol, effort default\n", output)
        status, output, unused_errors = self.run_command("accounts", "set", "--agent", "opencode", "--login", "none")
        self.assertEqual(output, "Changed: opencode.login, opencode.opencode_endpoint_key\n")
        self.assertIn(f"opencode: none, {stored}\n", self.run_command("accounts", "show")[1])
        for arguments, message in (
            (("--base-url", "http://endpoint.example/v1"), "sandboxapi: --base-url and --context need --agent"),
            (("--context", "8192"), "sandboxapi: --base-url and --context need --agent"),
            (("--agent", "opencode", "--login", "api-key"), "sandboxapi: OpenCode: the login must be one of endpoint"),
            (("--agent", "claude", "--login", "endpoint"), "sandboxapi: Claude Code: the login must be one of"),
            (("--agent", "codex", "--context", "8192"), "sandboxapi: Codex has no base URL and no context window."),
            (
                ("--agent", "opencode", "--login", "endpoint", "--base-url", ""),
                "sandboxapi: OpenCode: the endpoint login needs a base URL.",
            ),
        ):
            with self.subTest(arguments=arguments):
                status, unused_output, errors = self.run_command("accounts", "set", *arguments)
                self.assertTrue(errors.startswith(message), errors)
                self.assertEqual(status, 1)
