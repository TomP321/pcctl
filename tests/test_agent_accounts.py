"""The accounts folder: the image's reader and the backend's module read the same folder alike."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sandbox/image/lib"))
sys.path.insert(0, str(ROOT / "sandbox/api"))

from sandboxapi import agent_accounts
from sandboxd import account_store

FIXTURE = ROOT / "tests/fixtures/accounts"


def backend_view(folder):
    """The variables a worker gets, as the backend module reads the folder."""
    settings = agent_accounts.read_settings(folder)
    environment = {"SANDBOX_AUTONOMOUS": "1" if settings.autonomous else "0"}
    for agent in agent_accounts.AGENTS:
        stored = settings.agents[agent]
        environment[f"SANDBOX_{agent.upper()}_MODEL"] = stored.model
        environment[f"SANDBOX_{agent.upper()}_EFFORT"] = stored.effort
        if agent in agent_accounts.ENDPOINT_KEYS:
            used = stored.login is not agent_accounts.Login.NONE
            environment[f"SANDBOX_{agent.upper()}_BASE_URL"] = stored.base_url if used else ""
            environment[f"SANDBOX_{agent.upper()}_CONTEXT"] = str(stored.context)
        for name in agent_accounts.SECRETS[agent]:
            value = agent_accounts.read_secret(folder, name)
            if value:
                environment[name.upper()] = value
    return environment


class AgreementTest(unittest.TestCase):
    def test_both_readers_agree_on_the_fixture_and_its_variants(self):
        self.assertEqual(account_store.worker_environment(FIXTURE), backend_view(FIXTURE))
        self.assertEqual(account_store.worker_environment(FIXTURE)["SANDBOX_CODEX_EFFORT"], "")
        self.assertEqual(account_store.worker_environment(FIXTURE)["SANDBOX_AUTONOMOUS"], "0")
        self.assertNotIn("OPENAI_API_KEY", account_store.worker_environment(FIXTURE))
        opencode = {k: v for k, v in account_store.worker_environment(FIXTURE).items() if "OPENCODE" in k}
        self.assertEqual(
            opencode,
            {
                "SANDBOX_OPENCODE_MODEL": "fixture-model",
                "SANDBOX_OPENCODE_EFFORT": "high",
                "SANDBOX_OPENCODE_BASE_URL": "http://endpoint.example/v1",
                "SANDBOX_OPENCODE_CONTEXT": "200000",
                "OPENCODE_ENDPOINT_KEY": "fixture-endpoint-key",
            },
        )
        self.assertEqual(account_store.DEFAULT_CONTEXT, agent_accounts.DEFAULT_CONTEXT)
        self.assertEqual(set(account_store.worker_environment(FIXTURE)) - set(account_store.ACCOUNT_VARIABLES), set())
        self.assertEqual(account_store.DEFAULT_MODELS, dict(agent_accounts.DEFAULT_MODELS))
        self.assertEqual(account_store.EFFORTS, agent_accounts.EFFORTS)
        self.assertEqual(
            sorted(account_store.SECRET_VARIABLES),
            sorted(name.upper() for agent in agent_accounts.AGENTS for name in agent_accounts.SECRETS[agent]),
        )
        variants = (
            {},
            {"autonomous": "yes", "claude": "subscription", "codex": {"model": "", "effort": ["high"]}},
            {"autonomous": True, "claude": {"model": 7, "effort": "max"}, "codex": {"model": "gpt-fixture"}},
            {"opencode": {"login": "none", "base_url": "http://endpoint.example/v1", "context": 1024}},
            {"opencode": {"base_url": "http://endpoint.example/v1", "model": "fixture-model", "context": 4000001}},
            {"opencode": {"login": "subscription", "base_url": "http://endpoint.example/v1", "context": True}},
            {"opencode": {"login": "endpoint", "base_url": 7, "context": "8192", "effort": "max"}},
            {"opencode": {"login": ["none"], "base_url": "http://endpoint.example/v1", "context": 1023}},
            {"opencode": "endpoint"},
        )
        defaults = account_store.settings_environment({})
        names = ("SANDBOX_OPENCODE_MODEL", "SANDBOX_OPENCODE_BASE_URL", "SANDBOX_OPENCODE_CONTEXT")
        self.assertEqual([defaults[name] for name in names], ["", "", "131072"])
        login_none, login_missing = variants[3], variants[4]
        self.assertEqual(account_store.settings_environment(login_none)["SANDBOX_OPENCODE_BASE_URL"], "")
        self.assertEqual(
            account_store.settings_environment(login_missing)["SANDBOX_OPENCODE_BASE_URL"], "http://endpoint.example/v1"
        )
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "accounts"
            shutil.copytree(FIXTURE, folder)
            for document in variants:
                with self.subTest(document=document):
                    (folder / "settings.json").write_text(json.dumps(document))
                    self.assertEqual(account_store.worker_environment(folder), backend_view(folder))
            (folder / "settings.json").unlink()
            self.assertEqual(account_store.worker_environment(folder), backend_view(folder))
            self.assertIsNone(account_store.worker_environment(folder / "absent"))


if __name__ == "__main__":
    unittest.main()
