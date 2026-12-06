"""Exercise the accounts folder: selection rules, atomic writes, modes, hints and validation."""

import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sandboxapi.agent_accounts import (
    AccountChange,
    AccountsError,
    AgentChange,
    Login,
    change_from_document,
    import_environment,
    read_secret,
    read_settings,
    secret_state,
    update_accounts,
)

CLAUDE_KEY = "sk-ant-api03-" + "a" * 30
CLAUDE_TOKEN = "sk-ant-oat01-" + "b" * 30
OPENAI_KEY = "sk-proj-" + "c" * 30


def agent(name: str, **fields: object) -> AccountChange:
    """Build a change to one agent."""
    return AccountChange(agents={name: AgentChange(**fields)})  # type: ignore[arg-type]


class AgentAccountsTest(unittest.TestCase):
    """Write a folder in a temporary directory."""

    def setUp(self) -> None:
        """Name a folder that does not exist yet."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name) / "accounts"

    def test_defaults_of_an_empty_folder(self) -> None:
        settings = read_settings(self.folder)
        self.assertTrue(settings.autonomous)
        self.assertEqual(
            [(s.login, s.model, s.effort) for s in settings.agents.values()],
            [(Login.NONE, "claude-opus-5-5", ""), (Login.NONE, "gpt-6.2-sol", "")],
        )

    def test_selection_rules(self) -> None:
        changed = update_accounts(
            self.folder, agent("claude", login=Login.API_KEY, secrets={"anthropic_api_key": CLAUDE_KEY})
        )
        self.assertEqual(changed, ["claude.login", "claude.anthropic_api_key"])
        self.assertEqual(read_secret(self.folder, "anthropic_api_key"), CLAUDE_KEY)
        changed = update_accounts(
            self.folder, agent("claude", login=Login.SUBSCRIPTION, secrets={"claude_code_oauth_token": CLAUDE_TOKEN})
        )
        self.assertEqual(changed, ["claude.login", "claude.claude_code_oauth_token", "claude.anthropic_api_key"])
        self.assertEqual(read_secret(self.folder, "anthropic_api_key"), "")
        self.assertFalse((self.folder / "anthropic_api_key").exists())
        update_accounts(self.folder, agent("claude", login=Login.SUBSCRIPTION))
        self.assertEqual(read_secret(self.folder, "claude_code_oauth_token"), CLAUDE_TOKEN)
        with self.assertRaisesRegex(AccountsError, "needs an Anthropic API key"):
            update_accounts(self.folder, agent("claude", login=Login.API_KEY))
        with self.assertRaisesRegex(AccountsError, "used only with another login"):
            update_accounts(self.folder, agent("claude", secrets={"anthropic_api_key": CLAUDE_KEY}))
        update_accounts(self.folder, agent("codex", login=Login.API_KEY, secrets={"openai_api_key": OPENAI_KEY}))
        update_accounts(self.folder, agent("claude", login=Login.NONE))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["openai_api_key", "settings.json"])
        update_accounts(self.folder, agent("codex", login=Login.SUBSCRIPTION))
        self.assertEqual(read_secret(self.folder, "openai_api_key"), "")
        stored = json.loads((self.folder / "settings.json").read_text())
        self.assertEqual(stored, {"claude": {"login": "none"}, "codex": {"login": "subscription"}})

    def test_models_efforts_and_autonomous(self) -> None:
        changed = update_accounts(
            self.folder,
            AccountChange(autonomous=False, agents={"codex": AgentChange(model="gpt-fixture", effort="high")}),
        )
        self.assertEqual(changed, ["autonomous", "codex.model", "codex.effort"])
        settings = read_settings(self.folder)
        self.assertFalse(settings.autonomous)
        self.assertEqual((settings.agents["codex"].model, settings.agents["codex"].effort), ("gpt-fixture", "high"))
        self.assertEqual(update_accounts(self.folder, agent("codex", model="gpt-fixture")), [])
        self.assertEqual(
            update_accounts(self.folder, agent("codex", model="", effort="")), ["codex.model", "codex.effort"]
        )
        self.assertEqual(read_settings(self.folder).agents["codex"].model, "gpt-6.2-sol")
        self.assertNotIn("model", json.loads((self.folder / "settings.json").read_text())["codex"])

    def test_writes_are_private_and_atomic(self) -> None:
        update_accounts(self.folder, agent("codex", login=Login.API_KEY, secrets={"openai_api_key": OPENAI_KEY}))
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)
        for path in self.folder.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
        before = (self.folder / "settings.json").read_bytes()
        with (
            patch("sandboxapi.agent_accounts.store.json.dumps", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            update_accounts(self.folder, AccountChange(autonomous=False))
        self.assertEqual((self.folder / "settings.json").read_bytes(), before)
        with patch("pathlib.Path.replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            update_accounts(self.folder, AccountChange(autonomous=False))
        self.assertEqual((self.folder / "settings.json").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["openai_api_key", "settings.json"])

    def test_hints_never_show_more_than_four_characters(self) -> None:
        update_accounts(self.folder, agent("claude", login=Login.API_KEY, secrets={"anthropic_api_key": CLAUDE_KEY}))
        update_accounts(self.folder, agent("codex", login=Login.SUBSCRIPTION, secrets={"codex_auth_json": '{"a": 1}'}))
        self.assertEqual(secret_state(self.folder, "anthropic_api_key").hint, "…aaaa")
        self.assertTrue(secret_state(self.folder, "codex_auth_json").stored)
        self.assertIsNone(secret_state(self.folder, "codex_auth_json").hint)
        self.assertFalse(secret_state(self.folder, "openai_api_key").stored)

    def test_validation(self) -> None:
        refused = (
            agent("claude", login=Login.API_KEY, secrets={"anthropic_api_key": "sk-short"}),
            agent("claude", secrets={"claude_code_oauth_token": CLAUDE_KEY}),
            agent("codex", login=Login.SUBSCRIPTION, secrets={"codex_auth_json": "not json"}),
            agent("codex", login=Login.SUBSCRIPTION, secrets={"codex_auth_json": "WzFd"}),
            agent("codex", secrets={"anthropic_api_key": CLAUDE_KEY}),
            agent("codex", effort="extreme"),
            agent("codex", model="gpt fixture; rm"),
            AccountChange(agents={"other": AgentChange()}),
        )
        for change in refused:
            with self.subTest(change=change), self.assertRaises(AccountsError):
                update_accounts(self.folder, change)
        self.assertFalse(self.folder.exists())
        for document in (
            [],
            {"unknown": 1},
            {"autonomous": "yes"},
            {"claude": {"login": "password"}},
            {"claude": {"model": 5}},
            {"claude": {"secrets": {"anthropic_api_key": 5}}},
            {"claude": {"colour": "red"}},
        ):
            with self.subTest(document=document), self.assertRaises(AccountsError):
                change_from_document(document)
        change = change_from_document(
            {"autonomous": True, "codex": {"login": "none", "secrets": {"openai_api_key": None}}}
        )
        self.assertEqual(change.agents["codex"].login, Login.NONE)
        (self.folder).mkdir()
        (self.folder / "settings.json").write_text("{broken")
        with self.assertRaisesRegex(AccountsError, "cannot be read"):
            read_settings(self.folder)

    def test_import_of_the_former_environment(self) -> None:
        import_environment(
            self.folder,
            {"CLAUDE_LOGIN": "", "CODEX_LOGIN": "", "ANTHROPIC_API_KEY": CLAUDE_KEY, "SANDBOX_AUTONOMOUS": "1"},
        )
        stored = json.loads((self.folder / "settings.json").read_text())
        self.assertEqual(stored, {"autonomous": True, "claude": {"login": "api-key"}, "codex": {"login": "none"}})
