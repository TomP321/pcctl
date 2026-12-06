"""The compose files of sandbox/, the checkout as a deployment, and the move of an older deployment to that layout."""

import os
import re
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SANDBOX = ROOT / "sandbox"
sys.path.insert(0, str(SANDBOX / "src"))

from sandboxctl.bundle import bundle_files, is_bundle_source, write_bundle  # noqa: E402
from sandboxctl.common import CliError  # noqa: E402
from sandboxctl.compose_files import (  # noqa: E402
    OWN_SETTINGS,
    REFERENCE,
    command_line,
    compose_defaults,
    deployment_settings,
    listed_files,
)
from sandboxctl.deployment import data_path, deployment_from_dir, read_env  # noqa: E402
from sandboxctl.layout_migration import migrate_layout, needs_migration  # noqa: E402

COMPOSE_FILES = sorted(SANDBOX.glob("compose*.yaml"))
FIXTURE = ROOT / "tests/fixtures/old-deployment"


def example_settings():
    """Read env.example: the active settings and the commented ones, with their values."""
    active, commented = {}, {}
    for line in (SANDBOX / "env.example").read_text().splitlines():
        match = re.fullmatch(r"(#\s*)?([A-Z][A-Z0-9_]*)=(.*)", line.strip())
        if match:
            (commented if match.group(1) else active)[match.group(2)] = match.group(3).strip()
    return active, commented


class ComposeFilesTest(unittest.TestCase):
    def test_the_six_files_are_there(self):
        self.assertEqual(
            [path.name for path in COMPOSE_FILES],
            [
                "compose.dev.yaml",
                "compose.gpu-cdi.yaml",
                "compose.gpu.yaml",
                "compose.local.yaml",
                "compose.prod.yaml",
                "compose.yaml",
            ],
        )

    def test_every_file_parses_as_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        for path in COMPOSE_FILES:
            with self.subTest(path.name):
                document = yaml.safe_load(path.read_text())
                self.assertIsInstance(document, dict)
                self.assertIsInstance(document.get("services"), dict)

    def test_a_variable_without_a_default_is_one_of_the_deployment_settings(self):
        for path in COMPOSE_FILES:
            for name, unused_colon, operator, unused_value in REFERENCE.findall(path.read_text()):
                if operator != "-":
                    self.assertIn(name, OWN_SETTINGS, f"{path.name}: ${{{name}}} has no default")

    def test_env_example_holds_the_eight_and_comments_the_defaults(self):
        active, commented = example_settings()
        self.assertEqual(sorted(active), sorted(OWN_SETTINGS))
        self.assertNotIn("COMPOSE_FILE", {**active, **commented})
        defaults = compose_defaults(path.read_text() for path in COMPOSE_FILES)
        for name, value in commented.items():
            with self.subTest(name):
                self.assertIn(name, defaults)
                self.assertEqual(value, defaults[name].value)
        used = set(defaults) - set(OWN_SETTINGS)
        self.assertEqual(used - set(commented), set(), "a setting of the compose files missing from env.example")

    def test_ports_only_in_the_override_files(self):
        self.assertNotRegex((SANDBOX / "compose.yaml").read_text(), r"(?m)^\s+ports:")
        self.assertIn('"127.0.0.1:${HTTPS_PORT:-443}:443"', (SANDBOX / "compose.local.yaml").read_text())
        prod = (SANDBOX / "compose.prod.yaml").read_text()
        self.assertIn('"${BIND_ADDRESS:-0.0.0.0}:${HTTPS_PORT:-443}:443"', prod)
        self.assertIn("${SERVER_NAME:?", prod)
        self.assertIn("${CERTBOT_EMAIL:?", prod)

    def test_the_services_wait_for_init(self):
        text = (SANDBOX / "compose.yaml").read_text()
        self.assertIn('command: ["bootstrap"]', text)
        self.assertEqual(text.count("depends_on: *after-init"), 4)
        self.assertEqual(text.count("<<: *after-init"), 2)
        self.assertIn("condition: service_completed_successfully", text)

    def test_the_dev_override_mounts_the_checkout(self):
        text = (SANDBOX / "compose.dev.yaml").read_text()
        for mount in (
            "../pcctl:/opt/pcctl/pcctl:ro",
            "./image/lib/sandboxd:/opt/sandbox/lib/sandboxd:ro",
            "./docker/nginx/admin:/usr/share/nginx/admin:ro",
        ):
            self.assertIn(mount, text)
        self.assertIn("SANDBOX_DEV_SOURCE: ..", text)

    def test_manage_is_on_the_path_of_the_api_image(self):
        dockerfile = (SANDBOX / "docker/api/Dockerfile").read_text()
        self.assertIn("COPY docker-entrypoint.sh manage /usr/local/bin/", dockerfile)
        self.assertTrue(os.access(SANDBOX / "docker/api/manage", os.X_OK))
        self.assertIn("bootstrap)", (SANDBOX / "docker/api/docker-entrypoint.sh").read_text())


class CheckoutTest(unittest.TestCase):
    def test_the_checkout_is_a_deployment_without_env(self):
        self.assertTrue(is_bundle_source(SANDBOX))
        self.assertFalse(needs_migration(SANDBOX))
        self.assertFalse(write_bundle(SANDBOX))
        self.assertEqual(data_path(SANDBOX), SANDBOX / "data")
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            shutil.copyfile(SANDBOX / "compose.yaml", d / "compose.yaml")
            shutil.copyfile(SANDBOX / "compose.local.yaml", d / "compose.local.yaml")
            self.assertEqual(read_env(deployment_from_dir(directory)), {})
            self.assertEqual(listed_files(d), ["compose.yaml", "compose.local.yaml"])
            self.assertEqual(command_line(d), "docker compose -f compose.yaml -f compose.local.yaml")
            settings = deployment_settings(deployment_from_dir(directory))
            self.assertEqual(settings["SERVER_NAME"], "localhost")
            self.assertEqual(settings["NGINX_USE_LOCAL_CA"], "1")
            self.assertEqual(settings["SANDBOX_NAME"], "sandbox")

    def test_any_clone_is_left_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            (d / "src/sandboxctl").mkdir(parents=True)
            (d / "src/sandboxctl/__init__.py").write_text("")
            (d / "compose.yaml").write_text("services: {}\n")
            (d / "secrets").mkdir()
            self.assertTrue(is_bundle_source(d))
            self.assertFalse(needs_migration(d))
            self.assertFalse(write_bundle(d))
            self.assertEqual((d / "compose.yaml").read_text(), "services: {}\n")

    def test_a_folder_without_compose_files_is_not_a_deployment(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(CliError, "not a deployment"):
            read_env(deployment_from_dir(directory))


class LayoutMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        shutil.copyfile(FIXTURE / "compose.yaml", self.d / "compose.yaml")
        shutil.copyfile(FIXTURE / "compose.gpu.yaml", self.d / "compose.gpu.yaml")
        env = (FIXTURE / "env").read_text().replace("compose.gpu.yaml\n", "compose.gpu.yaml:compose.dev.yaml\n")
        (self.d / ".env").write_text(env + "# my own setting\nCUSTOM=keep\nSANDBOX_WORKER_MEMORY=3g # mine\n")
        (self.d / "compose.dev.yaml").write_text("services:\n  monitor:\n    volumes:\n      - ./records/x:/x:ro\n")
        for folder in ("secrets/gateway", "nginx/keys", "pricing", "accounts", "records", "sessions", "log/api"):
            (self.d / folder).mkdir(parents=True)
        (self.d / "secrets/admin_password").write_text("kept\n")
        (self.d / "secrets/accounts.env").write_text("ANTHROPIC_API_KEY=sk-ant-api03-" + "e" * 30 + "\n")
        (self.d / "records/journal.jsonl").write_text("{}\n")
        (self.d / "pricing/prices.json").write_text('{"custom": {}}\n')
        (self.d / "prices.json").symlink_to("pricing/prices.json")
        (self.d / "docker/api/sandboxapi").mkdir(parents=True)
        (self.d / "docker/api/sandboxapi/removed.py").write_text("")
        (self.d / ".gitignore").write_text("secrets/\n")
        (self.d / "compose.local.yaml").write_text("services: {}\n")
        patcher = patch("sandboxctl.layout_migration.out")
        self.out = patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_old_deployment_moves_under_data_once(self):
        self.assertTrue(needs_migration(self.d))
        self.assertTrue(migrate_layout(self.d))
        data = self.d / "data"
        self.assertEqual((data / "secrets/admin_password").read_text(), "kept\n")
        self.assertEqual((data / "records/journal.jsonl").read_text(), "{}\n")
        self.assertEqual((data / "pricing/prices.json").read_text(), '{"custom": {}}\n')
        self.assertFalse((self.d / "prices.json").exists())
        for folder in ("secrets", "nginx", "pricing", "accounts", "records", "sessions", "log"):
            self.assertFalse((self.d / folder).exists(), folder)
        self.assertEqual(
            (data / "compose-files").read_text(),
            "compose.yaml\ncompose.prod.yaml\ncompose.gpu.yaml\ncompose.custom-dev.yaml\n",
        )
        self.assertEqual((self.d / "compose.yaml.before-layout").read_text(), (FIXTURE / "compose.yaml").read_text())
        self.assertTrue((self.d / "compose.dev.yaml.before-layout").is_file())
        # not in use, but replaced by the release's file of that name
        self.assertEqual((self.d / "compose.local.yaml.before-layout").read_text(), "services: {}\n")
        self.assertIn("./data/records/x:/x:ro", (self.d / "compose.custom-dev.yaml").read_text())
        for name, contents in bundle_files().items():
            self.assertEqual((self.d / name).read_bytes(), contents, name)
        self.assertFalse((self.d / "docker/api/sandboxapi").exists())
        env = (self.d / ".env").read_text()
        self.assertNotIn("COMPOSE_FILE", env)
        for line in ("SERVER_NAME=example.org", "CUSTOM=keep", "SANDBOX_WORKER_MEMORY=3g # mine", "# my own setting"):
            self.assertIn(line, env)
        # equal to the defaults of the compose files: they go
        for name in ("SANDBOX_IMAGE", "HTTP_PORT", "BIND_ADDRESS", "TZ", "SANDBOX_ADMIN_KEYS"):
            self.assertNotIn(f"\n{name}=", env)
        self.assertEqual([line for line in env.splitlines() if line.startswith("SANDBOX_UID")], ["SANDBOX_UID=10001"])
        self.assertIn("data/", (self.d / ".gitignore").read_text().splitlines())
        self.assertTrue((data / "accounts/anthropic_api_key").is_file())
        self.assertEqual(stat.S_IMODE((data / "secrets/accounts.env.migrated").stat().st_mode), 0o600)
        before = {path: path.read_bytes() for path in self.d.rglob("*") if path.is_file()}
        self.assertFalse(needs_migration(self.d))
        self.assertFalse(migrate_layout(self.d))
        self.assertEqual({path: path.read_bytes() for path in self.d.rglob("*") if path.is_file()}, before)

    def test_a_local_deployment_gets_the_local_file(self):
        env = (self.d / ".env").read_text().replace("BIND_ADDRESS=0.0.0.0", "BIND_ADDRESS=127.0.0.1")
        (self.d / ".env").write_text(env.replace("COMPOSE_FILE=compose.yaml:compose.gpu.yaml:compose.dev.yaml\n", ""))
        migrate_layout(self.d)
        self.assertEqual((self.d / "data/compose-files").read_text(), "compose.yaml\ncompose.local.yaml\n")
        # compose.local.yaml binds the loopback address by itself
        self.assertNotIn("BIND_ADDRESS", (self.d / ".env").read_text())

    def test_a_clash_moves_nothing(self):
        (self.d / "data/records").mkdir(parents=True)
        with self.assertRaisesRegex(CliError, "records/ and data/records/"):
            migrate_layout(self.d)
        for folder in ("secrets", "nginx", "pricing", "accounts", "records", "sessions", "log"):
            self.assertTrue((self.d / folder).is_dir(), folder)
        self.assertFalse((self.d / "data/compose-files").exists())


if __name__ == "__main__":
    unittest.main()
