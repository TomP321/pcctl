"""The bootstrap of a deployment's data folder: what it creates, the modes, and that it never overwrites."""

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sandboxapi.bootstrap import Owner, bootstrap, main
from sandboxapi.key_files import key_lines

PRICES = '{"model": {"input": 1, "output": 2}}\n'


def mode(path: Path) -> int:
    """Read the permission bits of a path."""
    return stat.S_IMODE(path.stat().st_mode)


class BootstrapTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.owner = Owner(os.getuid(), os.getgid())

    def test_a_new_folder_gets_everything_once(self) -> None:
        created = bootstrap(self.data, self.owner, PRICES)
        self.assertIsNotNone(created.admin_password)
        self.assertTrue(created.api_key and created.api_key.startswith("sbx_"))
        self.assertEqual((self.data / "secrets/admin_password").read_text().strip(), created.admin_password)
        listed = [(name, key) for unused_number, name, key in key_lines((self.data / "secrets/api_keys").read_text())]
        self.assertEqual(listed, [("admin", created.api_key)])
        self.assertIn(f'"{created.api_key}" "admin";', (self.data / "nginx/keys/api_keys.map").read_text())
        self.assertIn("admin:sha256:", (self.data / "secrets/gateway/api_keys").read_text())
        self.assertEqual((self.data / "pricing/prices.json").read_text(), PRICES)
        self.assertTrue((self.data / "nginx/keys/restrictions.conf").is_file())
        self.assertEqual(json.loads((self.data / "accounts/settings.json").read_text()), {})
        self.assertEqual(mode(self.data / "accounts"), 0o700)
        for folder in ("records", "sessions", "log/api", "log/postgres", "log/nginx", "log/letsencrypt"):
            self.assertTrue((self.data / folder).is_dir(), folder)
        for path, expected in (
            ("secrets", 0o700),
            ("nginx", 0o700),
            ("secrets/launcher", 0o755),
            ("secrets/control", 0o700),
            ("secrets/control/token", 0o600),
            ("secrets/launcher/token", 0o644),
            ("secrets/postgres_password", 0o644),
            ("secrets/api_keys", 0o644),
        ):
            self.assertEqual(mode(self.data / path), expected, path)
        self.assertNotEqual(mode(self.data) & 0o002, 0o002)
        before = {path: path.read_bytes() for path in self.data.rglob("*") if path.is_file()}
        again = bootstrap(self.data, self.owner, "{}")
        self.assertEqual((again.admin_password, again.api_key), (None, None))
        self.assertEqual({path: path.read_bytes() for path in self.data.rglob("*") if path.is_file()}, before)

    def test_a_given_first_key_is_not_shown(self) -> None:
        created = bootstrap(self.data, self.owner, PRICES, "sbx_fixture_12345678901234567890")
        self.assertIsNone(created.api_key)
        self.assertIn("admin:sbx_fixture_12345678901234567890", (self.data / "secrets/api_keys").read_text())

    def test_keys_managed_by_the_api_are_not_replaced(self) -> None:
        (self.data / "nginx/keys").mkdir(parents=True)
        (self.data / "nginx/keys/api_keys.map").write_text("# Written by sandboxapi: do not edit.\n")
        created = bootstrap(self.data, self.owner, PRICES)
        self.assertIsNone(created.api_key)
        self.assertEqual((self.data / "nginx/keys/api_keys.map").read_text(), "# Written by sandboxapi: do not edit.\n")

    def test_folders_for_another_account_are_open_to_it(self) -> None:
        bootstrap(self.data, Owner(self.owner.uid + 1, self.owner.gid + 1), PRICES)
        for folder in ("records", "nginx/keys", "secrets/gateway", "pricing"):
            self.assertEqual(mode(self.data / folder), 0o777, folder)
        self.assertEqual(mode(self.data / "secrets/control/token"), 0o644)

    def test_as_root_what_is_made_goes_to_the_owner(self) -> None:
        with patch("os.getuid", return_value=0), patch("os.chown") as chown:
            bootstrap(self.data, Owner(12001, 12002), PRICES)
        given = {Path(call.args[0]).relative_to(self.data).as_posix() for call in chown.call_args_list}
        for path in (".", "records", "secrets", "secrets/admin_password", "secrets/control/token", "accounts"):
            self.assertIn(path, given)
        self.assertEqual({call.args[1:] for call in chown.call_args_list}, {(12001, 12002)})

    def test_main_prints_the_secrets_once(self) -> None:
        prices = Path(self.tmp.name) / "prices.json"
        prices.write_text(PRICES)
        environ = {"SANDBOX_UID": str(os.getuid()), "SANDBOX_GID": str(os.getgid())}
        for first in (True, False):
            output = io.StringIO()
            with patch.dict(os.environ, environ), contextlib.redirect_stdout(output):
                self.assertEqual(main([str(self.data), "--prices", str(prices)]), 0)
            self.assertEqual("Password:" in output.getvalue(), first)
            self.assertEqual("API key 'admin':" in output.getvalue(), first)
            self.assertIn("is ready", output.getvalue())


if __name__ == "__main__":
    unittest.main()
