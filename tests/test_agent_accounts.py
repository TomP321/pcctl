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
        environment[f"SANDBOX_{agent.upper()}_MODEL"] = settings.agents[agent].model
        environment[f"SANDBOX_{agent.upper()}_EFFORT"] = settings.agents[agent].effort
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
