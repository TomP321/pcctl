"""sandboxctl: the parts of `test` that need no sandbox."""

import hashlib
import json
import contextlib
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sandbox" / "src"))

from sandboxctl import VERSION
from sandboxctl.configuration import Configuration
from sandboxctl.deployment import (
    ApiKey,
    Deployment,
    edit_env,
    keys_path,
    launcher_token,
    read_env,
    read_keys,
    write_keys,
)
from sandboxctl.engine import worker_limits
from sandboxctl.images import PUBLIC_IMAGE, ImageKind, pick_image, variant_tag
from sandboxctl.testing.jobs import TESTS, sales_csv
from sandboxctl.testing.results import ResultStatus, check_result, run_test, test_message


def result(answer, files, head="Task t-20261202-150345-2b97 · claude · message 1 · answer · ~$0.12 at API prices"):
    listing = [f"Files in out/ ({len(files)}):"] + [
        f"  {n}  {size}  https://localhost/files/home/x/{n}" for n, size in files
    ]
    return "\n".join([head, "", answer, ""] + (listing if files else ["No files in out/."]) + ["", "Continue with ..."])


class TestJobs(unittest.TestCase):
    def test_audit_uses_platform_for_every_inspection(self) -> None:
        from sandboxctl.audit import audit

        with (
            patch("sandboxctl.audit.discover_engine"),
            patch("sandboxctl.audit.identity", return_value=[]),
            patch(
                "sandboxctl.audit.engine_capture",
                side_effect=[
                    Mock(returncode=0, stdout='[{"Config":{"User":"agent"}}]'),
                    Mock(stdout=""),
                    Mock(stdout="== end"),
                    Mock(stdout="123"),
                ],
            ) as capture,
        ):
            self.assertEqual(audit(Configuration({}), "fixture", platform="linux/arm64"), 0)
        self.assertEqual(capture.call_count, 4)
        for call in capture.call_args_list:
            args = call.args
            self.assertIn("--platform", args)
            self.assertEqual(args[args.index("--platform") + 1], "linux/arm64")

    def test_ten_jobs_each_with_files_to_check(self):
        self.assertEqual(len(TESTS), 10)
        self.assertEqual(len({t.name for t in TESTS}), 10)
        for t in TESTS:
            self.assertTrue(t.files, t.name)
            self.assertIn("out/", test_message(t, desktop=True))

    def test_headless_message_does_not_ask_for_the_desktop(self):
        for t in TESTS:
            self.assertNotIn("on the desktop", test_message(t, desktop=False), t.name)
        self.assertIn("on the desktop", test_message(TESTS[3], desktop=True))

    def test_answer_and_files_pass(self):
        t = TESTS[0]
        answer, files, problems = check_result(
            t,
            result(
                "The roots are −1,8793852416, 0,3472963553 and 1,5320888862.",
                [("plot.png", "44.1 KB"), ("solution.md", "2.2 KB")],
            ),
        )
        self.assertEqual(problems, [])
        self.assertEqual(files, [("plot.png", "44.1 KB"), ("solution.md", "2.2 KB")])
        self.assertTrue(answer.startswith("The roots"))

    def test_cubic_root_signs(self) -> None:
        check = TESTS[0].check
        self.assertIsNone(check("1.5320888862, 0.3472963553 and −1.8793852416"))
        self.assertIsNone(check("1.5320888862,0.3472963553,-1.8793852416"))
        for answer in (
            "1.5320888862, 0.3472963553 and 1.8793852416",
            "-1.5320888862, 0.3472963553 and -1.8793852416",
            "1.5320888862, -0.3472963553 and -1.8793852416",
        ):
            with self.subTest(answer=answer):
                self.assertIsNotNone(check(answer))

    def test_missing_empty_and_counted_files(self):
        t = TESTS[7]
        _, _, problems = check_result(
            t,
            result(
                "done", [("report.md", "2.0 KB"), ("a.png", "1.0 KB"), ("charts/b.png", "3.0 KB"), ("c.png", "0 bytes")]
            ),
        )
        self.assertEqual(problems, ["out/sales_clean.csv: missing or empty", "out/*.png: 2 of 3 files"])
        _, _, problems = check_result(
            TESTS[8],
            result(
                "ok",
                [
                    ("sudoku.py", "5.0 KB"),
                    ("test_sudoku.py", "3.0 KB"),
                    ("examples/easy.txt", "90 bytes"),
                    ("examples/hard.txt", "90 bytes"),
                    ("examples/evil.txt", "90 bytes"),
                ],
            ),
        )
        self.assertEqual(problems, [])

    def test_no_answer_and_wrong_figure(self):
        _, _, problems = check_result(TESTS[9], result("", [], head="Task t-1 · claude · message 1 · exit code 1"))
        self.assertIn("the agent did not answer: exit code 1", problems)
        _, _, problems = check_result(
            TESTS[3], result("The payment is 1,023.40 a month.", [("mortgage.xlsx", "30.0 KB")])
        )
        self.assertEqual(len(problems), 1)
        _, _, problems = check_result(
            TESTS[3], result("Rata 990,55 €, interessi 97.164 €.", [("mortgage.xlsx", "30.0 KB")])
        )
        self.assertEqual(problems, [])

    def test_finished_task_result(self):
        session = Mock(id="fixed-session")
        tool_result = (
            result(
                "The roots are −1,8793852416, 0,3472963553 and 1,5320888862.",
                [("plot.png", "44.1 KB"), ("solution.md", "2.2 KB")],
            ),
            0,
            False,
        )
        remote = Mock()
        with (
            patch("sandboxctl.testing.results.open_session", return_value=session),
            patch("sandboxctl.testing.results.start_session"),
            patch("sandboxctl.testing.results.call_tool", return_value=tool_result),
            patch("sandboxctl.testing.results.close_session") as close,
        ):
            completed = run_test(remote, TESTS[0], "claude", None, desktop=True, timeout_s=60)
        self.assertIs(completed.status, ResultStatus.OK)
        self.assertEqual(completed.task, "t-20261202-150345-2b97")
        self.assertEqual(completed.session, "fixed-session")
        self.assertEqual(completed.problems, [])
        self.assertEqual(completed.files, [("plot.png", "44.1 KB"), ("solution.md", "2.2 KB")])
        self.assertIn("~$0.12", completed.head)
        self.assertTrue(completed.answer.startswith("The roots"))
        close.assert_called_once_with(session)

    def test_preflight_waits_for_recording_to_be_alive(self):
        from sandboxctl.testing.preflight import preflight

        remote = Mock(base="https://fixture.invalid")
        session = Mock()
        status = '{"recording": {"alive": null}}'
        marker = "sandboxctl-test-123"
        module = "sandboxctl.testing.preflight"
        with (
            patch(f"{module}.remote_get", side_effect=[(200, ""), (401, ""), (200, status), (200, marker)]),
            patch(f"{module}.open_session", return_value=session),
            patch(f"{module}.start_session", return_value={"serverInfo": {"name": "fixture"}}),
            patch(
                f"{module}.post",
                return_value={"tools": [{"name": name} for name in ("shell", "files", "task", "screenshot")]},
            ),
            patch(f"{module}.call_tool", side_effect=[(marker, 0, False), ("", 1, False)]),
            patch(f"{module}.recording", side_effect=[{"alive": False}, {"alive": True}]) as recording,
            patch(f"{module}.close_session") as close,
            patch(f"{module}.time.sleep"),
            patch(f"{module}.time.time", return_value=123),
        ):
            self.assertEqual(preflight(remote), (True, 0))
        self.assertEqual(recording.call_count, 2)
        close.assert_called_once_with(session)

    def test_the_versions_of_an_image(self):
        pick = pick_image
        self.assertEqual(pick("tomp32/agent-sandbox:cpu"), "tomp32/agent-sandbox:cpu")
        self.assertEqual(pick("tomp32/agent-sandbox:cpu", cuda=True), "tomp32/agent-sandbox:cuda")
        self.assertEqual(pick("tomp32/agent-sandbox:cpu", headless=True), "tomp32/agent-sandbox:cpu-headless")
        self.assertEqual(
            pick("tomp32/agent-sandbox:cpu", cuda=True, headless=True), "tomp32/agent-sandbox:cuda-headless"
        )
        self.assertEqual(pick("tomp32/agent-sandbox:cuda", headless=True), "tomp32/agent-sandbox:cuda-headless")
        self.assertEqual(pick("tomp32/agent-sandbox:cpu-headless", cuda=True), "tomp32/agent-sandbox:cuda-headless")
        self.assertEqual(pick("registry.example.org:5000/box:1", cuda=True), "registry.example.org:5000/box:1-cuda")
        self.assertEqual(pick("agent-sandbox", headless=True), "agent-sandbox:headless")
        self.assertEqual(pick("tomp32/agent-sandbox:1.4.0-cpu", cuda=True), "tomp32/agent-sandbox:1.4.0-cuda")
        self.assertEqual(
            pick("tomp32/agent-sandbox:1.4.0-cpu", cuda=True, headless=True), "tomp32/agent-sandbox:1.4.0-cuda-headless"
        )
        self.assertEqual(
            pick("tomp32/agent-sandbox:1.4.0-cuda", headless=True), "tomp32/agent-sandbox:1.4.0-cuda-headless"
        )

    def test_one_version_for_the_tool_and_the_images(self):
        import sys

        sys.path.insert(0, str(ROOT))
        from pcctl import __version__

        self.assertEqual(VERSION, __version__)
        self.assertEqual(PUBLIC_IMAGE, f"tomp32/agent-sandbox:{__version__}-cpu")

    def test_sales_file_is_always_the_same(self):
        a, b = sales_csv(), sales_csv()
        self.assertEqual(a, b)
        self.assertEqual(a.splitlines()[0], "date,category,quantity,unit_price")
        self.assertGreater(len(a.splitlines()), 1400)


class TestImageTags(unittest.TestCase):
    def test_variant_tags(self):
        for tag, expected in (
            ("box", ("box", "box:cuda", "box:headless", "box:cuda-headless")),
            ("box:cpu", ("box:cpu", "box:cuda", "box:cpu-headless", "box:cuda-headless")),
            ("box:1", ("box:1", "box:1-cuda", "box:1-headless", "box:1-cuda-headless")),
            (
                "registry.example.org:5000/box",
                (
                    "registry.example.org:5000/box",
                    "registry.example.org:5000/box:cuda",
                    "registry.example.org:5000/box:headless",
                    "registry.example.org:5000/box:cuda-headless",
                ),
            ),
        ):
            self.assertEqual(
                tuple(variant_tag(tag, kind, desktop=desktop) for desktop in (True, False) for kind in ImageKind),
                expected,
            )


class TestDeployment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.deployment = Deployment(Path(self.tmp.name))
        self.path = self.deployment.path

    def write_accounts(self, values):
        sys.path.insert(0, str(ROOT / "sandbox/api"))
        from sandboxapi.agent_accounts import import_environment

        import_environment(self.path / "accounts", values)

    def read_secret(self, name):
        path = self.path / "accounts" / name
        return path.read_text().strip() if path.exists() else ""

    def test_login_none_clears_only_selected_credentials(self) -> None:
        from sandboxctl.accounts import cmd_login
        from sandboxctl.options import LoginOptions

        (self.path / ".env").write_text("SANDBOX_NAME=fixture\n")
        self.write_accounts(
            {
                "CLAUDE_LOGIN": "subscription",
                "CODEX_LOGIN": "api-key",
                "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-" + "a" * 30,
                "OPENAI_API_KEY": "sk-fixture-" + "b" * 30,
            }
        )
        with patch("sandboxctl.accounts.apply_accounts"), patch("sandboxctl.accounts.show_status"):
            cmd_login(Configuration({}), LoginOptions(dir=str(self.path), agent="claude", method="none", status=False))
            self.assertEqual(self.read_secret("claude_code_oauth_token"), "")
            self.assertEqual(self.read_secret("openai_api_key"), "sk-fixture-" + "b" * 30)
            cmd_login(Configuration({}), LoginOptions(dir=str(self.path), agent="codex", method="none", status=False))
        self.assertEqual(self.read_secret("openai_api_key"), "")
        settings = json.loads((self.path / "accounts/settings.json").read_text())
        self.assertEqual((settings["claude"]["login"], settings["codex"]["login"]), ("none", "none"))
        self.assertEqual(stat.S_IMODE((self.path / "accounts").stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.path / "accounts/settings.json").stat().st_mode), 0o600)

    def test_login_api_key_writes_the_folder(self) -> None:
        from sandboxctl.accounts import cmd_login
        from sandboxctl.common import CliError
        from sandboxctl.options import LoginOptions

        (self.path / ".env").write_text("SANDBOX_NAME=fixture\n")
        key = "sk-ant-api03-" + "c" * 30
        with patch("sandboxctl.accounts.apply_accounts"), patch("sandboxctl.accounts.show_status"):
            args = LoginOptions(dir=str(self.path), agent="claude", method="api-key", status=False)
            cmd_login(Configuration({"ANTHROPIC_API_KEY": key}), args)
            self.assertEqual(self.read_secret("anthropic_api_key"), key)
            self.assertEqual(stat.S_IMODE((self.path / "accounts/anthropic_api_key").stat().st_mode), 0o600)
            with self.assertRaises(CliError) as error:
                cmd_login(Configuration({"ANTHROPIC_API_KEY": "not-a-key"}), args)
            self.assertIn("expected format", str(error.exception))
            self.assertEqual(self.read_secret("anthropic_api_key"), key)

    def test_login_without_agent_asks_which_account_to_set_up(self) -> None:
        from sandboxctl.accounts import account_summary, cmd_login
        from sandboxctl.options import LoginOptions

        (self.path / ".env").write_text("SANDBOX_NAME=fixture\n")
        self.write_accounts(
            {"CLAUDE_LOGIN": "subscription", "CODEX_LOGIN": "api-key", "OPENAI_API_KEY": "sk-" + "d" * 30}
        )
        self.assertEqual(account_summary(self.deployment, "codex"), "Codex: API key")
        args = LoginOptions(dir=str(self.path), agent=None, method=None, status=False)
        for answer, expected in ((1, ["codex"]), (2, ["claude", "codex"])):
            with contextlib.ExitStack() as stack:
                stack.enter_context(self.subTest(answer=answer))
                for name in ("interactive", "show_status", "apply_accounts"):
                    stack.enter_context(patch("sandboxctl.accounts." + name, return_value=True))
                ask = stack.enter_context(patch("sandboxctl.accounts.ask", return_value=answer))
                choose = stack.enter_context(patch("sandboxctl.accounts.choose_login", return_value=None))
                cmd_login(Configuration({}), args)
                self.assertEqual(
                    ask.call_args.args[1],
                    ["Claude Code: subscription", "Codex: API key", "both"],
                )
                self.assertEqual([call.args[2] for call in choose.call_args_list], expected)

    def test_key_sync_rejects_malformed_file_and_name(self) -> None:
        from sandboxctl.common import CliError
        from sandboxctl.keys import cmd_key
        from sandboxctl.options import KeyOptions

        (self.path / ".env").touch()
        path = keys_path(self.deployment)
        path.parent.mkdir()
        config = Configuration({"SANDBOX_API_KEY": "a" * 24})
        args = KeyOptions(dir=str(self.path), action="sync", name="admin")
        with patch("sandboxctl.keys.reload_proxy") as reload:
            for malformed in ("no-separator", "bad name:" + "b" * 24, "valid:short"):
                with self.subTest(malformed=malformed):
                    path.write_text(malformed + "\n")
                    with self.assertRaises(CliError):
                        cmd_key(config, args)
                    self.assertEqual(path.read_text(), malformed + "\n")
                    self.assertFalse((self.path / "nginx").exists())
            path.write_text("valid:" + "b" * 24 + "\n")
            args.name = "bad name"
            with self.assertRaises(CliError):
                cmd_key(config, args)
            path.write_bytes(b"bad\xff")
            args.name = "admin"
            with self.assertRaises(CliError):
                cmd_key(config, args)
            self.assertEqual(path.read_bytes(), b"bad\xff")
            reload.assert_not_called()
            path.write_text("valid:" + "b" * 24 + "\n")
            self.assertEqual(cmd_key(config, args), 0)
            self.assertEqual(
                read_keys(self.deployment), {"admin": ApiKey("admin", "a" * 24), "valid": ApiKey("valid", "b" * 24)}
            )
            reload.assert_called_once()

    def test_env_editing(self):
        env = self.path / ".env"
        env.write_text("# comment\n X = old\nY=unchanged=too\n#X=commented\n")
        edit_env(self.deployment, {"X": "new", "Z": "added"})
        self.assertEqual(env.read_text(), "# comment\nX=new\nY=unchanged=too\n#X=commented\nZ=added\n")
        self.assertEqual(read_env(self.deployment), {"X": "new", "Y": "unchanged=too", "Z": "added"})
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o644)

    def test_three_views_of_keys(self):
        keys = {name: ApiKey(name, value) for name, value in (("z", "synthetic_z"), ("a", "synthetic_a"))}
        write_keys(self.deployment, keys)
        self.assertEqual(read_keys(self.deployment), keys)
        self.assertEqual(
            keys_path(self.deployment).read_text(),
            "# name:key, managed by `sandboxctl key`. These keys open the sandbox: keep them private.\na:synthetic_a\nz:synthetic_z\n",
        )
        self.assertEqual(
            (self.path / "nginx/keys/api_keys.map").read_text(),
            '# Written by sandboxctl: do not edit.\n"synthetic_a" "a";\n"synthetic_z" "z";\n',
        )
        self.assertEqual(
            (self.path / "secrets/gateway/api_keys").read_text(),
            "# Written by sandboxctl: do not edit.\n"
            + "".join(
                f"{name}:sha256:{hashlib.sha256(keys[name].value.encode()).hexdigest()}\n" for name in sorted(keys)
            ),
        )
        for path, mode in (
            ("secrets/api_keys", 0o644),
            ("nginx/keys/api_keys.map", 0o644),
            ("secrets/gateway/api_keys", 0o644),
        ):
            self.assertEqual(stat.S_IMODE((self.path / path).stat().st_mode), mode)
        launcher_token(self.deployment)
        token = self.path / "secrets/launcher/token"
        before = token.read_bytes()
        launcher_token(self.deployment)
        self.assertEqual(token.read_bytes(), before)

    def test_worker_limits(self):
        for gb, expected in (
            (1, ("2g", "1")),
            (8, ("4g", "3")),
            (16, ("8g", "3")),
            (23, ("8g", "3")),
            (24, None),
            (64, None),
            (None, None),
        ):
            with self.subTest(gb=gb), patch.dict(os.environ, {"SANDBOX_DOCKER": "/bin/false"}):
                with patch(
                    "sandboxctl.engine.run",
                    return_value=subprocess.CompletedProcess([], 0, str(gb * 2**30) if gb else "", ""),
                ):
                    want = (
                        {}
                        if expected is None
                        else {
                            "SANDBOX_WORKER_MEMORY": expected[0],
                            "SANDBOX_MAX_WORKERS": expected[1],
                            "SANDBOX_MAX_SESSIONS": expected[1],
                        }
                    )
                    self.assertEqual(worker_limits(Configuration.from_env()), want)

    def test_rendering_against_golden_deployments(self):
        fake = self.path / "engine"
        fake.write_text('#!/bin/sh\ncase "$*" in info) echo nvidia.com/gpu=all;; *) exit 1;; esac\n')
        fake.chmod(0o755)
        for case, flags in (
            ("public", []),
            ("local", ["--local", "--https-port", "9443", "--http-port", "9080"]),
            ("cuda", ["--cuda", "--headless"]),
            ("gpu", ["--gpu"]),
            ("cdi", ["--gpu"]),
        ):
            with self.subTest(case=case):
                target = self.path / case
                env = dict(
                    os.environ,
                    SANDBOX_DOCKER=str(fake) if case == "cdi" else "/bin/false",
                    SANDBOX_API_KEY="sbx_fixture_12345678901234567890",
                )
                subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "sandbox/sandboxctl"),
                        "init",
                        str(target),
                        "--name",
                        "fixture",
                        "--tz",
                        "UTC",
                        "--domain",
                        "example.org",
                        "--email",
                        "a@example.org",
                        "--claude",
                        "none",
                        "--codex",
                        "none",
                        "--no-start",
                        *flags,
                    ],
                    env=env,
                    check=True,
                    capture_output=True,
                )
                golden = ROOT / "tests/golden" / case
                self.assertTrue((target / "docker/nginx/admin/index.html").is_file())
                self.assertEqual(
                    (target / "prices.json").read_bytes(), (ROOT / "sandbox/image/share/prices.json").read_bytes()
                )
                self.assertTrue((target / "prices.json").is_symlink())
                token = target / "secrets/control/token"
                self.assertGreaterEqual(len(token.read_text().strip()), 43)
                self.assertNotEqual(token.read_text(), (target / "secrets/launcher/token").read_text())
                self.assertEqual(stat.S_IMODE((target / "accounts").stat().st_mode), 0o700)
                self.assertFalse((target / "secrets/accounts.env").exists())
                for secret in ("postgres_password", "api_secret", "admin_password"):
                    self.assertEqual(stat.S_IMODE((target / "secrets" / secret).stat().st_mode), 0o644)
                self.assertEqual(stat.S_IMODE((target / "secrets").stat().st_mode), 0o700)
                self.assertTrue((target / "docker/api/sandboxapi/app.py").is_file())
                for expected in golden.rglob("*"):
                    if expected.is_file() and not expected.relative_to(golden).is_relative_to("docker/nginx/admin"):
                        self.assertEqual(
                            (target / expected.relative_to(golden)).read_bytes(),
                            expected.read_bytes(),
                            str(expected.relative_to(golden)),
                        )


class ComposeVolumesTest(unittest.TestCase):
    def test_every_volume_has_a_name_or_a_deployment_path(self):
        import re

        compose = (ROOT / "sandbox/src/sandboxctl/templates/compose.yaml").read_text()
        services, unused_separator, tail = compose.partition("\nvolumes:\n")
        declared = set(re.findall(r"^  ([a-z_-]+):", tail.partition("\nnetworks:")[0], re.M))
        mounts = re.findall(r"^      - ([^:#\s]+(?::[^#\s]+)?)", services, re.M)
        sources = [mount.split(":")[0] for mount in mounts if ":/" in mount]
        self.assertTrue(sources)
        for mount in mounts:
            # an entry without a source is an anonymous volume: its data has no name to find or back up
            if mount.startswith("/") and ":" not in mount:
                self.fail(f"anonymous volume {mount}")
        for source in sources:
            if not source.startswith(("./", "/", "${")):
                self.assertIn(source, declared, f"volume {source} is not declared")
        self.assertIn("postgres-data:/var/lib/postgresql\n", compose)


class TestZipapp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = ROOT / "dist/sandboxctl"
        if not cls.archive.is_file():
            subprocess.run(["make", "sandboxctl"], cwd=ROOT, check=True)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(self.archive), *args],
            env=dict(os.environ, SANDBOX_DOCKER="/bin/false", SANDBOX_API_KEY="sbx_fixture_12345678901234567890"),
            capture_output=True,
            text=True,
        )

    def test_version(self):
        result = self.run_cli("--version")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, f"sandboxctl {VERSION}\n", ""))

    def test_list(self):
        result = self.run_cli("test", "--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 11)
        for job in TESTS:
            self.assertIn(job.name, result.stdout)

    def test_init(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "fixture"
            result = self.run_cli(
                "init",
                str(target),
                "--domain",
                "example.org",
                "--email",
                "a@example.org",
                "--tz",
                "UTC",
                "--claude",
                "none",
                "--codex",
                "none",
                "--no-start",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (target / "prices.json").read_bytes(), (ROOT / "sandbox/image/share/prices.json").read_bytes()
            )
            golden = ROOT / "tests/golden/public"
            self.assertTrue((target / "docker/nginx/admin/index.html").is_file())
            for expected in golden.rglob("*"):
                if expected.is_file() and not expected.relative_to(golden).is_relative_to("docker/nginx/admin"):
                    self.assertEqual((target / expected.relative_to(golden)).read_bytes(), expected.read_bytes())

    def test_checkout_required(self):
        for cmd in ("build", "snapshot"):
            result = self.run_cli(cmd)
            self.assertEqual(
                (result.returncode, result.stderr), (1, "sandboxctl: this command needs a repository checkout.\n")
            )


if __name__ == "__main__":
    unittest.main()


class ProxyCertificateRepairTest(unittest.TestCase):
    LOG = (
        'proxy-1  | nginx: [emerg] SSL_CTX_use_PrivateKey("/etc/letsencrypt/live/example.org/privkey.pem") failed '
        "(SSL: error:05800074:x509 certificate routines::key values mismatch)\n"
    )

    def run_repair(self, local_ca, state="restarting"):
        from sandboxctl import lifecycle

        calls = []

        def fake_compose(configuration, d, *args, **kwargs):
            calls.append(args)
            stdout = state if args[0] == "ps" else self.LOG if args[0] == "logs" else ""
            return subprocess.CompletedProcess(args, 0, stdout, "")

        with tempfile.TemporaryDirectory() as d:
            Path(d, ".env").write_text(f"SERVER_NAME=example.org\nNGINX_USE_LOCAL_CA={1 if local_ca else 0}\n")
            with patch.object(lifecycle, "compose", fake_compose), patch.object(lifecycle.time, "sleep"):
                lifecycle.repair_proxy_certificate(Configuration({}), Path(d))
        return calls

    def test_local_ca_certificate_is_made_again(self):
        calls = self.run_repair(local_ca=True)
        self.assertIn(("stop", "proxy"), calls)
        self.assertIn(
            ("run", "--rm", "--no-deps", "--entrypoint", "rm", "proxy", "-rf", "/etc/letsencrypt/live/example.org"),
            calls,
        )
        self.assertEqual(calls[-1], ("up", "-d", "proxy"))

    def test_lets_encrypt_certificate_is_left_alone(self):
        calls = self.run_repair(local_ca=False)
        self.assertFalse([c for c in calls if c[0] in ("stop", "run", "up")])

    def test_running_proxy_is_left_alone(self):
        calls = self.run_repair(local_ca=True, state="running")
        self.assertFalse([c for c in calls if c[0] in ("logs", "stop", "run", "up")])


class OwnershipMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        (self.d / ".env").write_text("SANDBOX_NAME=fixture\nSANDBOX_IMAGE=fixture:cpu\n")
        (self.d / "compose.yaml").write_text("tmpfs:\n  - /run/user/1000:uid=1000,gid=1000,mode=0700\n")
        for folder in ("records", "sessions", "test-results"):
            (self.d / folder).mkdir()
        self.configuration = Configuration({})
        from sandboxctl import ownership

        inspected = subprocess.CompletedProcess([], 0, "", "")
        for name, value in (("discover_engine", Mock()), ("engine_capture", Mock(return_value=inspected))):
            patcher = patch.object(ownership, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_compose(self, owners, chown_result=0):
        calls = []

        def compose(configuration, directory, *args, **kwargs):
            self.assertEqual(directory, self.d)
            calls.append(args)
            if kwargs.get("interactive_io"):
                return chown_result
            return subprocess.CompletedProcess(args, 0, "\n".join(owners) + "\n", "")

        return compose, calls

    def test_migration_checks_tops_and_changes_only_mismatched_trees(self):
        from sandboxctl import ownership

        compose, calls = self.fake_compose(
            ["10001:10001", "1000:1000", "10001:10001", "1000:1000", "10001:10001", "1000:1000", "10001:1000"]
        )
        with patch.object(ownership, "compose", compose), patch.object(ownership, "out") as out:
            ownership.migrate_ownership(
                ownership.check_ownership(self.configuration, self.d), self.configuration, self.d
            )
        prefix = (
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--user",
            "root",
            "--volume",
            "fixture_workers:/workers",
            "--volume",
            f"{self.d}/records:/ownership/records",
            "--volume",
            f"{self.d}/sessions:/ownership/sessions",
            "--volume",
            f"{self.d}/test-results:/ownership/test-results",
        )
        self.assertEqual(calls[0][: len(prefix)], prefix)
        self.assertEqual(
            calls[0][-6:],
            (
                "/home/agent",
                "/home/agent/work/tasks",
                "/workers",
                "/ownership/records",
                "/ownership/sessions",
                "/ownership/test-results",
            ),
        )
        self.assertEqual(
            calls[1],
            prefix
            + (
                "--entrypoint",
                "chown",
                "sandbox",
                "-hR",
                "10001:10001",
                "/home/agent",
                "/workers",
                "/ownership/sessions",
                "/ownership/test-results",
            ),
        )
        out.assert_called_once()
        self.assertIn(ownership.RUNTIME_ENTRY, (self.d / "compose.yaml").read_text())

    def test_matching_owners_do_not_trigger_chown(self):
        from sandboxctl import ownership

        (self.d / "test-results").rmdir()
        for owner in ("10001:10001", "1000:1000"):
            with self.subTest(owner=owner):
                uid, gid = owner.split(":")
                (self.d / ".env").write_text(f"SANDBOX_NAME=fixture\nSANDBOX_UID={uid}\nSANDBOX_GID={gid}\n")
                compose, calls = self.fake_compose([owner] * 6)
                with patch.object(ownership, "compose", compose), patch.object(ownership, "out") as out:
                    ownership.migrate_ownership(
                        ownership.check_ownership(self.configuration, self.d), self.configuration, self.d
                    )
                self.assertEqual(len(calls), 1)
                self.assertNotIn("/ownership/test-results", calls[0])
                out.assert_not_called()
                self.assertIn(ownership.RUNTIME_ENTRY, (self.d / "compose.yaml").read_text())

    def test_custom_owners_and_image_mismatch(self):
        from sandboxctl import ownership
        from sandboxctl.common import CliError

        (self.d / ".env").write_text("SANDBOX_NAME=fixture\nSANDBOX_UID=12001\nSANDBOX_GID=12002\n")
        compose, calls = self.fake_compose(["12001:12002", "10001:10001"] + ["12001:12002"] * 5)
        with patch.object(ownership, "compose", compose):
            ownership.migrate_ownership(
                ownership.check_ownership(self.configuration, self.d), self.configuration, self.d
            )
        self.assertEqual(calls[1][-2:], ("12001:12002", "/home/agent"))
        compose, calls = self.fake_compose(["10001:10001"] * 7)
        with patch.object(ownership, "compose", compose), self.assertRaisesRegex(CliError, "SANDBOX_UID/SANDBOX_GID"):
            ownership.check_ownership(self.configuration, self.d)
        self.assertEqual(len(calls), 1)

    def test_proxy_ownership_changes_only_mismatched_ids(self):
        from sandboxctl import ownership
        from sandboxctl.configuration import HostIdentity

        identity = HostIdentity("worker", "workers", 12001, 12002)
        for owners, changes in (
            (["12001:12002"] * 2, ()),
            (["#16 naming to fixture-nginx", "#16 DONE 0.3s", "12001:12002", "10001:10001"], ("/etc/local_ca",)),
        ):
            calls = []

            def compose(configuration, directory, *args, **kwargs):
                calls.append(args)
                if kwargs.get("interactive_io"):
                    return 0
                return subprocess.CompletedProcess(args, 0, "\n".join(owners) if "stat" in args else "", "")

            with patch.object(ownership, "compose", compose):
                ownership.migrate_proxy_ownership(self.configuration, self.d, identity)
            self.assertEqual(len(calls), 3 if changes else 1)
            if changes:
                self.assertEqual(calls[1], ("stop", "proxy"))
                self.assertEqual(calls[2][-len(changes) - 1 :], ("12001:12002", *changes))

    def test_failed_chown_stops_before_up(self):
        from sandboxctl import lifecycle, ownership
        from sandboxctl.common import CliError

        compose, calls = self.fake_compose(["10001:10001"] + ["1000:1000"] * 6, chown_result=1)
        with (
            patch.object(ownership, "compose", compose),
            patch.object(lifecycle, "compose") as up,
            patch.object(lifecycle, "stop_old_identity"),
        ):
            with self.assertRaisesRegex(CliError, "cannot change sandbox file ownership"):
                lifecycle.start(self.configuration, self.d)
        up.assert_not_called()
        self.assertEqual(len(calls), 2)
        self.assertIn("/run/user/1000:", (self.d / "compose.yaml").read_text())

    def test_upgrade_migrates_before_up(self):
        from sandboxctl import lifecycle, ownership
        from sandboxctl.options import UpgradeOptions

        calls = []

        def fake_compose(configuration, directory, *args, **kwargs):
            calls.append(args)
            if args[0] == "run" and "--entrypoint" in args and "sh" in args:
                self.assertIn("SANDBOX_IMAGE=new:cpu", (directory / ".env").read_text())
                return subprocess.CompletedProcess(args, 0, "10001:10001\n" + "1000:1000\n" * 6, "")
            if kwargs.get("interactive_io"):
                return 0
            return subprocess.CompletedProcess(args, 0, "sandbox healthy", "")

        with (
            patch.object(ownership, "compose", fake_compose),
            patch.object(lifecycle, "compose", fake_compose),
            patch.object(lifecycle, "discover_engine"),
            patch.object(lifecycle, "engine_call", return_value=0),
            patch.object(lifecycle, "worker_containers", return_value=[]),
            patch.object(lifecycle, "repair_proxy_certificate"),
        ):
            self.assertEqual(
                lifecycle.cmd_upgrade(self.configuration, UpgradeOptions(dir=str(self.d), image="new:cpu")), 0
            )
        self.assertEqual([call[0] for call in calls], ["run", "stop", "run", "up", "ps"])
        self.assertEqual(calls[1], ("stop", "sandbox", "monitor", "launcher"))
        self.assertIn("chown", calls[2])
        self.assertIn(ownership.RUNTIME_ENTRY, (self.d / "compose.yaml").read_text())

    def test_remove_uses_image_only_if_normal_removal_fails(self):
        from sandboxctl import lifecycle, ownership
        from sandboxctl.options import RemoveOptions

        args = RemoveOptions(dir=str(self.d), yes=True)
        for blocked in (False, True):
            with (
                self.subTest(blocked=blocked),
                patch.object(lifecycle, "worker_containers", return_value=[]),
                patch.object(lifecycle, "compose", return_value=0) as compose,
                patch.object(lifecycle, "discover_engine"),
                patch.object(lifecycle, "engine_capture", return_value=subprocess.CompletedProcess([], 0, "", "")),
                patch.object(ownership, "discover_engine"),
                patch.object(ownership, "engine_call", return_value=0) as call,
                patch.object(
                    ownership.shutil, "rmtree", side_effect=[PermissionError(), None] if blocked else [None]
                ) as remove,
            ):
                self.assertEqual(lifecycle.cmd_remove(self.configuration, args), 0)
                compose.assert_called_once_with(
                    self.configuration, self.d, "down", "-v", "--remove-orphans", interactive_io=True
                )
                self.assertEqual(remove.call_count, 2 if blocked else 1)
                if blocked:
                    self.assertEqual(
                        call.call_args.args[1:],
                        (
                            "run",
                            "--rm",
                            "--user",
                            "root",
                            "--entrypoint",
                            "find",
                            "--volume",
                            f"{self.d}:/deployment",
                            "fixture:cpu",
                            "/deployment",
                            "-mindepth",
                            "1",
                            "-delete",
                        ),
                    )
                else:
                    call.assert_not_called()

    def test_init_chowns_output_directories_to_configured_ids_when_root(self):
        from sandboxctl.cli import main

        target = self.d / "new"
        target.mkdir()
        (target / ".env").write_text(
            "SANDBOX_USER=worker\nSANDBOX_GROUP=workers\nSANDBOX_UID=12001\nSANDBOX_GID=12002\n"
        )
        from sandboxctl import ownership

        with (
            patch.dict(os.environ, {"SANDBOX_DOCKER": "/bin/false"}),
            patch("sandboxctl.ownership.os.getuid", return_value=0),
            patch("sandboxctl.ownership.os.chown") as chown,
        ):
            self.assertEqual(
                main(
                    [
                        "init",
                        str(target),
                        "--domain",
                        "example.org",
                        "--email",
                        "a@example.org",
                        "--claude",
                        "none",
                        "--codex",
                        "none",
                        "--no-start",
                    ]
                ),
                0,
            )
        self.assertEqual(
            [call.args for call in chown.call_args_list],
            [
                (target / "pricing", 12001, 12002),
                (target / "log/nginx", 12001, 12002),
                (target / "log/letsencrypt", 12001, 12002),
                (target / "accounts", 12001, 12002),
                (target / "secrets/control", 12001, 12002),
                (target / "secrets/control/token", 12001, 12002),
                (target / "secrets/postgres_password", 12001, 12002),
                (target / "secrets/api_secret", 12001, 12002),
                (target / "secrets/admin_password", 12001, 12002),
                (target / "log/api", 12001, 12002),
                (target / "log/postgres", 12001, 12002),
                (target / "secrets/api_keys", 12001, 12002),
                (target / "nginx/keys", 12001, 12002),
                (target / "secrets/gateway", 12001, 12002),
                (target / "records", 12001, 12002),
                (target / "sessions", 12001, 12002),
                # each agent's choice is written, then the folder and its files are given to the host user
                (target / "accounts", 12001, 12002),
                (target / "accounts/settings.json", 12001, 12002),
                (target / "accounts", 12001, 12002),
                (target / "accounts/settings.json", 12001, 12002),
            ],
        )
        self.assertEqual(stat.S_IMODE((target / "secrets/control/token").stat().st_mode), 0o600)
        contents = (target / "compose.yaml").read_text()
        self.assertIn(ownership.RUNTIME_ENTRY, contents)
        self.assertIn(ownership.LAUNCHER_IDS, contents)
        env = read_env(Deployment(target))
        for key in ("SANDBOX_USER", "SANDBOX_GROUP", "SANDBOX_UID", "SANDBOX_GID"):
            default = "agent" if key in ("SANDBOX_USER", "SANDBOX_GROUP") else "10001"
            self.assertIn(f"        {key}: ${{{key}:-{default}}}", contents)
            contents = contents.replace(f"${{{key}:-{default}}}", env[key])
        self.assertIn("/run/user/12001:uid=12001,gid=12002", contents)
        self.assertIn("      SANDBOX_UID: 12001\n      SANDBOX_GID: 12002", contents)
        self.assertIn("        SANDBOX_USER: worker", contents)
        self.assertIn("        SANDBOX_GROUP: workers", contents)


class ProxyEnvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name) / "fixture"
        self.env = dict(os.environ, SANDBOX_DOCKER="/bin/false", SANDBOX_API_KEY="sbx_fixture_12345678901234567890")

    def run_init(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "sandbox/sandboxctl"), "init", str(self.d), *args],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def test_template_only(self):
        result = self.run_init()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SERVER_NAME", result.stderr)
        self.assertIn("CERTBOT_EMAIL", result.stderr)
        self.assertIn("NGINX_USE_LOCAL_CA=1", result.stderr)
        self.assertEqual(list(self.d.iterdir()), [self.d / ".env"])
        from sandboxctl.proxy import template

        self.assertEqual((self.d / ".env").read_text(), template("env.example"))
        for key, value in (
            ("SANDBOX_USER", "agent"),
            ("SANDBOX_GROUP", "agent"),
            ("SANDBOX_UID", "10001"),
            ("SANDBOX_GID", "10001"),
        ):
            self.assertIn(f"{key}={value}\n", template("env.example"))

    def test_account_defaults_and_boundaries(self):
        from sandboxctl.configuration import HostIdentity, host_identity

        self.assertEqual(host_identity({}), HostIdentity("agent", "agent", 10001, 10001))
        self.assertEqual(
            host_identity(
                {"SANDBOX_USER": "_worker", "SANDBOX_GROUP": "worker-1", "SANDBOX_UID": "1000", "SANDBOX_GID": "65533"}
            ),
            HostIdentity("_worker", "worker-1", 1000, 65533),
        )

    def test_invalid_account_settings(self):
        self.d.mkdir()
        for key, value in (
            ("SANDBOX_USER", "Bad"),
            ("SANDBOX_USER", "9bad"),
            ("SANDBOX_GROUP", "bad group"),
            ("SANDBOX_GROUP", "a" * 33),
            ("SANDBOX_UID", "999"),
            ("SANDBOX_UID", "no"),
            ("SANDBOX_GID", "65534"),
            ("SANDBOX_GID", "1000.5"),
        ):
            with self.subTest(key=key, value=value):
                (self.d / ".env").write_text(f"{key}={value}\n")
                result = self.run_init("--domain", "example.org", "--local-ca", "--no-start")
                self.assertEqual(result.returncode, 1)
                self.assertIn(key, result.stderr)
                self.assertFalse((self.d / "compose.yaml").exists())

    def test_env_and_cli_overrides(self):
        from sandboxctl.connect import base_url
        from sandboxctl.deployment import deployment_from_dir, read_env

        self.d.mkdir()
        path = self.d / ".env"
        path.write_text(
            "# Keep this comment\nSERVER_NAME=private.example # Keep this too\nNGINX_USE_LOCAL_CA=1\n"
            "NGINX_STAGING=1\nSANDBOX_IMAGE=custom:cpu-headless\nSANDBOX_NAME=custom\n"
            "SANDBOX_RESOLUTION=1280x720\nTZ=UTC\nHTTP_PORT=8080\nHTTPS_PORT=8443 # preferred port\n"
            "BIND_ADDRESS=127.0.0.1\nCOMPOSE_FILE=compose.yaml:compose.gpu.yaml\n"
            "CLAUDE_LOGIN=none\nCODEX_LOGIN=api-key\nSANDBOX_WORKER_MEMORY=3g\nCUSTOM=keep\n"
        )
        result = self.run_init("--https-port", "9443", "--codex", "none", "--no-start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# Keep this comment", path.read_text())
        # an older .env names the logins: init takes them, the command line first, then drops the lines
        self.assertNotIn("_LOGIN=", path.read_text())
        settings = json.loads((self.d / "accounts/settings.json").read_text())
        self.assertEqual((settings["claude"]["login"], settings["codex"]["login"]), ("none", "none"))
        self.assertIn("SERVER_NAME=private.example # Keep this too", path.read_text())
        self.assertIn("HTTPS_PORT=9443 # preferred port", path.read_text())
        env = read_env(deployment_from_dir(str(self.d)))
        for key, value in (
            ("SANDBOX_NAME", "custom"),
            ("SANDBOX_IMAGE", "custom:cpu-headless"),
            ("NGINX_STAGING", "1"),
            ("NGINX_USE_LOCAL_CA", "1"),
            ("HTTP_PORT", "8080"),
            ("BIND_ADDRESS", "127.0.0.1"),
            ("SANDBOX_RESOLUTION", "1280x720"),
            ("TZ", "UTC"),
            ("SANDBOX_WORKER_MEMORY", "3g"),
            ("CUSTOM", "keep"),
        ):
            self.assertEqual(env[key], value)
        self.assertEqual(base_url(env), "https://private.example:9443")
        self.assertTrue((self.d / "compose.gpu.yaml").is_file())
        self.assertFalse((self.d / "nginx/user_conf.d").exists())
        self.assertIn("ENVSUBST_VARS: SERVER_NAME", (self.d / "compose.yaml").read_text())
        proxy = self.d / "docker/nginx"
        self.assertIn("listen 443 ssl default_server;", (proxy / "nginx.conf.template").read_text())
        self.assertIn("/etc/letsencrypt/live/${SERVER_NAME}/fullchain.pem", (proxy / "nginx.conf.template").read_text())
        self.assertIn("USER ${SANDBOX_USER}:${SANDBOX_GROUP}", (proxy / "Dockerfile").read_text())
        self.assertIn("include /etc/nginx/sandbox_keys/api_keys.map", (proxy / "nginx.conf").read_text())
        for folder in ("log/nginx", "log/letsencrypt"):
            self.assertTrue((self.d / folder).is_dir())
        self.assertEqual(stat.S_IMODE((self.d / "nginx").stat().st_mode), 0o700)
        # the api service, running as another account than the test, rewrites the map
        self.assertEqual(stat.S_IMODE((self.d / "nginx/keys").stat().st_mode), 0o755 if os.getuid() == 10001 else 0o777)

    def test_migration_preserves_other_compose_services_and_is_idempotent(self):
        from sandboxctl import lifecycle, ownership, proxy
        from sandboxctl.options import DirectoryOptions

        self.d.mkdir()
        env = self.d / ".env"
        env.write_text("# user comment\nSANDBOX_NAME=fixture\nSANDBOX_DOMAIN=example.org\nSTAGING=1\nUSE_LOCAL_CA=0\n")
        original = (
            "name: fixture\nservices:\n  sandbox:\n    image: custom:cpu\n\n"
            "  proxy:\n    image: old-proxy\n    volumes:\n"
            "      - ./nginx/user_conf.d:/etc/nginx/user_conf.d:ro\n\n"
            "volumes:\n  letsencrypt:\n  local_ca:\n"
        )
        compose = self.d / "compose.yaml"
        compose.write_text(original)
        keys = self.d / "nginx/keys"
        keys.mkdir(parents=True)
        (keys / "api_keys.map").write_text("# key map\n")
        old_config = self.d / "nginx/user_conf.d"
        old_config.mkdir()
        (old_config / "sandbox.conf").write_text("old")
        completed = subprocess.CompletedProcess([], 0, "", "")
        healthy = subprocess.CompletedProcess([], 0, "sandbox healthy", "")
        with (
            patch.object(
                ownership,
                "compose",
                side_effect=[
                    subprocess.CompletedProcess([], 0, "0:0\n0:0\n", ""),
                    completed,
                    0,
                ],
            ) as call,
            patch.object(
                lifecycle, "check_ownership", return_value=ownership.OwnershipPlan("10001:10001", (), (), None)
            ),
            patch.object(lifecycle, "compose", side_effect=[0, healthy]),
            patch.object(lifecycle, "repair_proxy_certificate"),
            patch.object(lifecycle, "out") as out,
        ):
            self.assertEqual(lifecycle.cmd_start(Configuration({}), DirectoryOptions(dir=str(self.d))), 0)
            self.assertFalse(proxy.migrate_proxy(Configuration({}), self.d))
            self.assertIn("https://example.org/mcp", out.call_args.args[0])
        self.assertEqual(call.call_count, 3)
        self.assertEqual(call.call_args_list[1].args[-2:], ("stop", "proxy"))
        self.assertEqual(
            call.call_args_list[2].args[-5:], ("proxy", "-hR", "10001:10001", "/etc/letsencrypt", "/etc/local_ca")
        )
        self.assertEqual((self.d / "compose.yaml.before-proxy").read_text(), original)
        self.assertIn("  sandbox:\n    image: custom:cpu", compose.read_text())
        self.assertIn("  api:", compose.read_text())
        self.assertIn("  postgres:", compose.read_text())
        self.assertTrue((self.d / "compose.yaml.before-api").is_file())
        self.assertIn("context: ./docker/nginx", compose.read_text())
        self.assertEqual(
            env.read_text(),
            "# user comment\nSANDBOX_NAME=fixture\nSERVER_NAME=example.org\nNGINX_STAGING=1\nNGINX_USE_LOCAL_CA=0\nSANDBOX_ADMIN_KEYS=admin,admin-ui\n",
        )
        self.assertFalse(old_config.exists())

    def test_current_layout_proxy_migration_and_backups(self):
        from sandboxctl import lifecycle, ownership, proxy
        from sandboxctl.options import DirectoryOptions

        self.d.mkdir()
        (self.d / ".env").write_text("SANDBOX_NAME=fixture\nSERVER_NAME=example.org\n")
        context = self.d / "docker/nginx"
        originals = {
            "Dockerfile": "FROM old\nUSER legacy:legacy\n",
            "logrotate": "create 600 legacy legacy\n",
            "routes/monitor.conf": "old monitor route\n",
        }
        for name in proxy.PROXY_FILES:
            if name == "routes/admin.conf":
                continue
            path = context / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(originals.get(name, proxy.proxy_contents(name)))
        compose = self.d / "compose.yaml"
        original = (
            proxy.template("compose.yaml")
            .replace(
                proxy.PROXY_BUILD.search(proxy.PROXY_SERVICE.search(proxy.template("compose.yaml")).group()).group(),
                "    build: ./docker/nginx\n",
            )
            .replace(ownership.RUNTIME_ENTRY, "/run/user/10001:uid=10001,gid=10001,mode=0700")
            .replace(ownership.LAUNCHER_IDS, "")
        )
        compose.write_text(original)
        healthy = subprocess.CompletedProcess([], 0, "sandbox healthy", "")
        with (
            patch.object(
                lifecycle,
                "check_ownership",
                side_effect=lambda configuration, d: ownership.OwnershipPlan(
                    "10001:10001", (), (), ownership.updated_runtime(d)
                ),
            ),
            patch.object(lifecycle, "stop_old_identity"),
            patch.object(lifecycle, "compose", side_effect=[0, healthy, 0, healthy]),
            patch.object(lifecycle, "repair_proxy_certificate"),
            patch.object(
                ownership, "compose", return_value=subprocess.CompletedProcess([], 0, "10001:10001\n" * 4, "")
            ) as call,
            patch.object(proxy, "out") as out,
        ):
            for unused in range(2):
                self.assertEqual(lifecycle.cmd_start(Configuration({}), DirectoryOptions(dir=str(self.d))), 0)
            self.assertEqual(call.call_count, 2)
            self.assertTrue(all("stat" in c.args for c in call.call_args_list))
            out.assert_called_once()
        self.assertTrue((context / "admin/index.html").is_file())
        self.assertNotIn("$cookie_sandbox_key", (context / "nginx.conf").read_text())
        self.assertIn("Content-Security-Policy", (context / "routes/admin.conf").read_text())
        self.assertEqual(compose.read_text(), proxy.template("compose.yaml"))
        self.assertEqual((self.d / "compose.yaml.before-host-user").read_text(), original)
        for name in proxy.PROXY_FILES:
            path = context / name
            self.assertEqual(path.read_text(), proxy.proxy_contents(name))
            backup = path.with_name(path.name + ".before-host-user")
            if name in originals:
                self.assertEqual(backup.read_text(), originals[name])
            else:
                self.assertFalse(backup.exists())

    def test_pinned_upgrade_still_migrates_old_proxy(self):
        from sandboxctl import lifecycle
        from sandboxctl.options import UpgradeOptions

        self.d.mkdir()
        (self.d / ".env").write_text(f"SANDBOX_IMAGE={PUBLIC_IMAGE}\n")
        with (
            patch.object(lifecycle, "migrate_proxy", return_value=True) as migrate,
            patch.object(lifecycle, "migrate_api", return_value=False),
            patch.object(lifecycle, "start", return_value=True) as start,
            patch.object(lifecycle, "engine_call") as pull,
        ):
            self.assertEqual(lifecycle.cmd_upgrade(Configuration({}), UpgradeOptions(dir=str(self.d), image=None)), 0)
        migrate.assert_called_once_with(Configuration({}), self.d)
        start.assert_called_once_with(Configuration({}), self.d)
        pull.assert_not_called()


class OwnershipMountsTest(unittest.TestCase):
    def test_a_missing_workers_volume_is_not_mounted(self):
        from sandboxctl.ownership import migration_mounts

        with tempfile.TemporaryDirectory() as d:
            mounts, paths = migration_mounts(Path(d), "fixture", workers=False)
        self.assertEqual((mounts, paths), ([], ["/home/agent", "/home/agent/work/tasks"]))


def template_compose():
    from sandboxctl.proxy import template

    return template("compose.yaml")


class ApiDeploymentTest(unittest.TestCase):
    def test_migration_is_idempotent(self):
        from sandboxctl.api import migrate_api
        from sandboxctl.proxy import template

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / ".env").write_text("SANDBOX_NAME=fixture\nSANDBOX_ADMIN_KEYS=admin\n")
            original = template("compose.yaml")
            old = original[: original.index("  postgres:\n")] + original[original.index("  proxy:\n") :]
            old = old.replace("  postgres-data:\n", "").replace("networks: [inside, default]", "networks: [inside]")
            old = old.replace("depends_on: [sandbox, monitor, api]", "depends_on: [sandbox, monitor]")
            old = old.replace("${SANDBOX_ADMIN_KEYS-admin,admin-ui}", "${SANDBOX_ADMIN_KEYS-admin}")
            (target / "compose.yaml").write_text(old)
            self.assertTrue(migrate_api(target))
            self.assertEqual((target / "compose.yaml.before-api").read_text(), old)
            self.assertEqual((target / "compose.yaml").read_text(), original)
            password = (target / "secrets/admin_password").read_text()
            self.assertFalse(migrate_api(target))
            self.assertEqual((target / "secrets/admin_password").read_text(), password)

    def test_build_context_drops_removed_sources(self):
        from sandboxctl.api import migrate_api

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / ".env").write_text("SANDBOX_NAME=fixture\n")
            (target / "compose.yaml").write_text(template_compose())
            stale = (target / "docker/api/sandboxapi/views.py", target / "docker/api/build/lib/x.py")
            for path in stale:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("removed from the sources\n")
            self.assertTrue(migrate_api(target))
            for path in stale:
                self.assertFalse(path.exists(), path)
            self.assertFalse((target / "docker/api/build").exists())
            for name in ("Dockerfile", "logrotate", "docker-entrypoint.sh", "sandboxapi/app.py", "pyproject.toml"):
                self.assertTrue((target / "docker/api" / name).is_file(), name)
            self.assertFalse(migrate_api(target))

    def test_key_routes_through_running_api(self):
        from sandboxctl.keys import cmd_key
        from sandboxctl.options import KeyOptions

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / ".env").write_text("SANDBOX_NAME=fixture\n")
            (target / "docker/api").mkdir(parents=True)
            (target / "docker/api/Dockerfile").touch()
            args = KeyOptions(dir=str(target), action="add", name="client", value=None, rotate=False, show=False)
            with patch(
                "sandboxctl.keys.compose", side_effect=[subprocess.CompletedProcess([], 0, "api\n", ""), 0]
            ) as compose:
                self.assertEqual(cmd_key(Configuration({"SANDBOX_DOCKER": "/bin/false"}), args), 0)
                self.assertEqual(
                    compose.call_args.args[2:],
                    ("exec", "-T", "api", "docker-entrypoint.sh", "manage", "key", "add", "client"),
                )

    def test_offline_key_change_preserves_published_ip_rules(self):
        from sandboxctl.deployment import ApiKey, Deployment, write_keys

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            restrictions = target / "nginx/keys/restrictions.conf"
            restrictions.parent.mkdir(parents=True)
            text = "# Written by sandboxapi: do not edit.\n"
            for suffix in ("a", "b"):
                text += (
                    f"map $sandbox_client_{suffix} $sandbox_allowed_{suffix} {{\n"
                    "    default 0;\n    ~^restricted$ $sandbox_network_0;\n}\n"
                )
            restrictions.write_text(text)
            write_keys(
                Deployment(target),
                {
                    "restricted": ApiKey("restricted", "sbx_fixture_12345678901234567890"),
                    "new": ApiKey("new", "sbx_fixture_09876543210987654321"),
                },
            )
            published = restrictions.read_text()
            self.assertEqual(published.count("~^restricted$ $sandbox_network_0;"), 2)
            self.assertEqual(published.count("~^new$ 1;"), 2)


OLD_COMPOSE = """name: fixture
services:
  sandbox:
    image: ${SANDBOX_IMAGE}
    env_file:
      - ./secrets/accounts.env          # the Claude / OpenAI account of this sandbox (see the file)
    environment:
      SANDBOX_NAME: fixture
    volumes:
      - home:/home/agent
    networks: [inside]

  launcher:
    image: ${SANDBOX_IMAGE}
    env_file:
      - ./secrets/accounts.env          # handed on to the tasks' containers
    volumes:
      - ./secrets/launcher:/etc/sandbox/launcher:ro
    networks: [inside]

  api:
    image: fixture-api
    volumes:
      - ./pricing:/pricing
    healthcheck:
      retries: 10

volumes:
  home:

networks:
  inside:
"""


class AccountMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def test_accounts_env_and_logins_move_to_the_folder_once(self):
        from sandboxctl.account_migration import migrate_accounts, migrate_compose

        (self.d / ".env").write_text("SANDBOX_NAME=fixture\nCLAUDE_LOGIN=api-key\nCODEX_LOGIN=subscription\nTZ=UTC\n")
        (self.d / "secrets").mkdir()
        legacy = self.d / "secrets/accounts.env"
        key = "sk-ant-api03-" + "e" * 30
        legacy.write_text(
            f"# comment\nCLAUDE_CODE_OAUTH_TOKEN=\nANTHROPIC_API_KEY={key}\nOPENAI_API_KEY=\n"
            'CODEX_AUTH_JSON={"tokens": {}}\nSANDBOX_AUTONOMOUS=0\nSANDBOX_CLAUDE_MODEL=claude-fixture\n'
            "SANDBOX_CLAUDE_EFFORT=high\n#SANDBOX_CODEX_MODEL=gpt-commented\n"
        )
        legacy.chmod(0o600)
        compose = self.d / "compose.yaml"
        compose.write_text(OLD_COMPOSE)
        with patch("sandboxctl.account_migration.out"):
            self.assertTrue(migrate_accounts(self.d))
        folder = self.d / "accounts"
        settings = json.loads((folder / "settings.json").read_text())
        self.assertEqual(
            settings,
            {
                "autonomous": False,
                "claude": {"login": "api-key", "model": "claude-fixture", "effort": "high"},
                "codex": {"login": "subscription"},
            },
        )
        self.assertEqual((folder / "anthropic_api_key").read_text().strip(), key)
        self.assertEqual((folder / "codex_auth_json").read_text().strip(), '{"tokens": {}}')
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()), ["anthropic_api_key", "codex_auth_json", "settings.json"]
        )
        for path in (folder / "settings.json", folder / "anthropic_api_key", self.d / "secrets/accounts.env.migrated"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertFalse(legacy.exists())
        self.assertEqual((self.d / ".env").read_text(), "SANDBOX_NAME=fixture\nTZ=UTC\n")
        self.assertEqual((self.d / "compose.yaml.before-accounts").read_text(), OLD_COMPOSE)
        contents = compose.read_text()
        self.assertNotIn("env_file", contents)
        for line in (
            "      - ./accounts:/run/secrets:ro\n",
            "      - ./accounts:/etc/sandbox/accounts:ro\n",
            "      - ./secrets/control:/etc/sandbox/control:ro\n",
            "      - ./accounts:/accounts\n",
            "      - ./secrets/control/token:/run/sandbox/control_token:ro\n",
            "      retries: 10\n    networks: [inside, default]\n",
        ):
            self.assertIn(line, contents)
        self.assertTrue((self.d / "secrets/control/token").is_file())
        with patch("sandboxctl.account_migration.out"):
            self.assertFalse(migrate_accounts(self.d))
        self.assertEqual(compose.read_text(), contents)
        self.assertEqual((self.d / "compose.yaml.before-accounts").read_text(), OLD_COMPOSE)
        compose.write_text((ROOT / "sandbox/src/sandboxctl/templates/compose.yaml").read_text())
        self.assertFalse(migrate_compose(self.d))


class PricesTest(unittest.TestCase):
    def test_routes_through_running_api(self):
        from sandboxctl.cli import main
        from sandboxctl import prices

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / ".env").write_text("SANDBOX_NAME=fixture\n")
            with (
                patch.object(prices.shutil, "which", return_value="/bin/docker"),
                patch.object(prices, "compose", side_effect=[Mock(returncode=0, stdout="api\n"), 0]) as compose,
            ):
                self.assertEqual(main(["prices", directory, "--dry-run"]), 0)
                self.assertEqual(
                    compose.call_args_list[0].args[1:], (target, "ps", "--status", "running", "--services", "api")
                )
                self.assertEqual(
                    compose.call_args_list[1].args[1:],
                    (target, "exec", "-T", "api", "docker-entrypoint.sh", "manage", "prices", "--dry-run"),
                )
                self.assertTrue(compose.call_args_list[1].kwargs["interactive_io"])
            with (
                patch.object(prices.shutil, "which", return_value="/bin/docker"),
                patch.object(prices, "compose", return_value=Mock(returncode=0, stdout="")),
                patch("sys.stderr") as errors,
            ):
                self.assertEqual(main(["prices", directory]), 1)
                self.assertIn("start the deployment first", str(errors.write.call_args_list))

    def test_migration_keeps_deployment_prices_and_compose_backup(self):
        from sandboxctl.price_deployment import migrate_prices, PRICE_ENV, PRICE_MOUNT, API_MOUNT

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / ".env").write_text("SANDBOX_NAME=fixture\n")
            compose = target / "compose.yaml"
            original = template_compose().replace(PRICE_ENV, "").replace(PRICE_MOUNT, "").replace(API_MOUNT, "")
            compose.write_text(original)
            path = target / "prices.json"
            custom = '{"custom": {"input": 1, "output": 2}}'
            path.write_text(custom)
            self.assertTrue(migrate_prices(target))
            self.assertEqual(compose.read_text(), template_compose())
            self.assertEqual((target / "compose.yaml.before-prices").read_text(), original)
            self.assertEqual(path.read_text(), custom)
            self.assertEqual((target / "pricing/prices.json").read_text(), custom)
            self.assertTrue(path.is_symlink())
            folder = target / "pricing"
            if os.getuid() == 0:
                self.assertEqual(folder.stat().st_uid, 10001)
            elif os.getuid() != 10001:
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o777)
                folder.chmod(0o755)
            mtime = path.stat().st_mtime_ns
            self.assertFalse(migrate_prices(target))
            self.assertEqual(path.stat().st_mtime_ns, mtime)
            if os.getuid() not in (0, 10001):
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o777)
