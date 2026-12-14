"""Pure-logic coverage for the programs installed in the sandbox image."""

import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sandbox/image/lib"))

from sandboxd import accounts, limits, usage
from sandboxd.session import Config as SessionConfig, Session
from sandboxd.session.service import Availability, service_table, supervise
from sandboxd.session.services import RestartAction, restart_action
from sandboxd.session.settings import x_authority, x_display


class RecorderPruneTest(unittest.TestCase):
    def test_prune_survives_disappearing_segment(self) -> None:
        from sandboxd import recorder

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            segment = path / "segment.mp4"
            segment.touch()
            config = replace(recorder.Config.from_env(), dir=path)
            original = Path.stat
            calls = 0

            def disappearing_stat(file: Path, **kwargs: object) -> os.stat_result:
                nonlocal calls
                if file == segment:
                    calls += 1
                    if calls == 2:
                        raise FileNotFoundError(file)
                return original(file, **kwargs)

            with patch.object(Path, "stat", disappearing_stat), patch.object(Path, "is_file", return_value=True):
                recorder.prune(config)
            self.assertGreaterEqual(calls, 2)


class NumericConfigurationTest(unittest.TestCase):
    def test_malformed_numeric_environment_uses_defaults(self) -> None:
        from sandboxd.launcher.configuration import Config as LauncherConfig
        from sandboxd.monitor.configuration import Config as MonitorConfig
        from sandboxd.configuration import UsageConfig, RecorderConfig

        for config, key, field, default in (
            (LauncherConfig, "SANDBOX_WORKER_IDLE_S", "idle_s", 300),
            (LauncherConfig, "SANDBOX_WORKER_CPUS", "cpus", 0),
            (MonitorConfig, "SANDBOX_MONITOR_KEEP_GB", "keep", 50e9),
            (UsageConfig, "SANDBOX_USAGE_TOP", "top", 5),
            (RecorderConfig, "SANDBOX_WATCH_FPS", "fps", 12),
        ):
            with self.subTest(key=key), patch.dict(os.environ, {key: "abc"}, clear=True):
                with contextlib.redirect_stderr(io.StringIO()) as stderr:
                    self.assertEqual(getattr(config.from_env(), field), default)
                self.assertEqual(len(stderr.getvalue().splitlines()), 1)
                self.assertIn(key, stderr.getvalue())


class SessionTest(unittest.TestCase):
    def test_service_table_desktop_and_headless(self):
        available = Availability(True, True, True, True)
        with patch.dict(
            os.environ, {"SANDBOX_RESOLUTION": "800x600", "SANDBOX_MCP_LISTEN": "0.0.0.0:9999"}, clear=True
        ):
            config = SessionConfig.from_env()
        session = Session(replace(config, desktop=True))
        services = service_table(session, available)
        self.assertEqual(
            [s.name for s in services],
            [
                "exectrace",
                "system-bus",
                "dbus",
                "pipewire",
                "wireplumber",
                "gnome-shell",
                "pcctld",
                "recorder",
                "usage",
                "mcp",
            ],
        )
        self.assertEqual([s.name for s in services if s.vital], ["dbus"])
        shell = next(s for s in services if s.name == "gnome-shell")
        self.assertEqual(shell.argv, ["gnome-shell", "--headless", "--wayland", "--virtual-monitor", "800x600"])
        self.assertEqual(shell.ready_timeout, 120)
        self.assertEqual((shell.on_line.func, shell.on_line.args), (x_display, (session,)))
        self.assertEqual((shell.after_start.func, shell.after_start.args), (x_authority, (session,)))
        self.assertEqual(services[-1].argv, [config.pcctl, "mcp", "--http", "0.0.0.0:9999"])
        headless = Session(replace(config, desktop=False, listen=""))
        self.assertEqual(
            [s.name for s in service_table(headless, available)], ["exectrace", "system-bus", "dbus", "pcctld", "usage"]
        )
        self.assertEqual(
            [s.name for s in service_table(headless, Availability(False, False, False, False))], ["dbus", "pcctld"]
        )

    def test_restart_policy(self):
        decide = lambda alive, vital, elapsed, pause=4: restart_action(
            alive=alive, vital=vital, elapsed=elapsed, pause=pause
        )
        self.assertEqual(decide(True, False, 60), RestartAction.KEEP)
        self.assertEqual(decide(True, True, 60.001), RestartAction.RESET)
        self.assertEqual(decide(False, True, 0), RestartAction.EXIT)
        self.assertEqual(decide(False, False, 3.99), RestartAction.WAIT)
        self.assertEqual(decide(False, False, 4), RestartAction.RESTART)

    def test_vital_service_exit_status_is_returned(self) -> None:
        from unittest.mock import Mock
        from sandboxd.session.services import Service

        for status in (23, 0, -9):
            with self.subTest(status=status):
                session = Session(SessionConfig.from_env())
                vital = Service(session, "fixture", ["fixture"], vital=True)
                vital.proc = Mock(returncode=status)
                vital.proc.poll.return_value = status
                with (
                    patch.object(session.stopping, "wait", side_effect=[False, True]),
                    contextlib.redirect_stdout(io.StringIO()) as stdout,
                ):
                    self.assertEqual(supervise(session, [vital]), status)
                self.assertIn(f"status {status}", stdout.getvalue())

    def test_vital_service_startup_exit_status_is_returned(self) -> None:
        from unittest.mock import Mock
        from sandboxd.session import service
        from sandboxd.session.services import Service

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            config = replace(SessionConfig.from_env(), runtime=directory, log_dir=directory, desktop=False)
            session = Session(config)
            vital = Service(session, "fixture", ["fixture"], vital=True)
            vital.proc = Mock(returncode=17)
            vital.proc.poll.return_value = 17
            with (
                patch.object(service, "attach_accounts"),
                patch.object(service, "write_env_file"),
                patch.object(service, "describe_graphics"),
                patch.object(service.Availability, "detect", return_value=Availability(False, False, False, False)),
                patch.object(service, "service_table", return_value=[vital]),
                patch.object(service, "start_service", return_value=False),
                patch.object(service.signal, "signal"),
                patch.object(Path, "unlink"),
                patch.object(Path, "stat", side_effect=FileNotFoundError),
                patch.object(Path, "mkdir"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(service.serve(session), 17)

    def test_the_deployment_decides_whether_opencode_gets_a_screenshot_after_each_action(self) -> None:
        from sandboxd.session.settings import register_agents

        on, off = {"SANDBOX_OPENCODE_SCREENSHOT": "1"}, {"SANDBOX_OPENCODE_SCREENSHOT": "0"}
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(SessionConfig.from_env().opencode_screenshot)
        with tempfile.TemporaryDirectory() as directory:
            stored = Path(directory) / ".config" / "pcctl" / "config.json"
            for env, wanted in ((on, True), (off, False), (on, True)):
                with patch.dict(os.environ, env):
                    config = replace(SessionConfig.from_env(), home=directory, config_home=str(stored.parents[1]))
                with patch("sandboxd.session.settings.subprocess.run") as run:
                    run.return_value.stdout = run.return_value.stderr = ""
                    register_agents(Session(replace(config, pcctl="pcctl-fixture")))
                self.assertEqual(run.call_args.args[0], ["pcctl-fixture", "ensure", "--quiet"])
                written = json.loads(stored.read_text())
                self.assertEqual((written["opencode_feedback_screenshot"], written["pointer_glide_ms"]), (wanted, 300))

    def test_supervision_retains_backoff_and_vital_exit(self):
        from sandboxd.session.services import Service

        session = Session(SessionConfig.from_env())
        svc = Service(session, "fixture", ["fixture"])
        svc.pause, svc.last_start = 20.0, 0.0
        with (
            patch.object(session.stopping, "wait", side_effect=[False, True]),
            patch("sandboxd.session.service.start_service", return_value=True) as start,
            patch("sandboxd.session.service.time.monotonic", return_value=20),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(supervise(session, [svc]), 0)
        start.assert_called_once_with(svc)
        self.assertEqual(svc.pause, 30.0)

        session = Session(SessionConfig.from_env())
        vital = Service(session, "dbus", ["fixture"], vital=True)
        with (
            patch.object(session.stopping, "wait", side_effect=[False, True]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(supervise(session, [vital]), 1)
        self.assertTrue(session.stopping.is_set())


class AccountTest(unittest.TestCase):
    def apply(self, home, env, files=None):
        home.mkdir(exist_ok=True)
        notes = home / "notes"
        notes.write_text("Fixture instructions.\n")
        secrets = home / "secrets"
        secrets.mkdir(exist_ok=True)
        for name, value in (files or {}).items():
            (secrets / name).write_text(value)
        env_out = home / "accounts.env"
        with patch.dict(
            os.environ,
            {"HOME": str(home), "SANDBOX_NOTES": str(notes), "SANDBOX_ENV_OUT": str(env_out), **env},
            clear=True,
        ):
            config = replace(accounts.Config.from_env(), secrets_dir=secrets)
        with patch("sandboxd.accounts.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(accounts.serve(config, ["apply"]), 0)
            return env_out.read_text(), stdout.getvalue(), run.call_args_list

    def test_credential_combinations_and_precedence(self):
        auth = '{"tokens": {"refresh_token": "fixture"}}'
        cases = [
            ({}, {}, "", False, False),
            ({"ANTHROPIC_API_KEY": "fixture-api-key"}, {}, "ANTHROPIC_API_KEY=fixture-api-key\n", False, False),
            (
                {"CLAUDE_CODE_OAUTH_TOKEN": "fixture-oauth", "ANTHROPIC_API_KEY": "fixture-api-key"},
                {},
                "CLAUDE_CODE_OAUTH_TOKEN=fixture-oauth\n",
                False,
                False,
            ),
            ({"OPENAI_API_KEY": "fixture-openai"}, {}, "OPENAI_API_KEY=fixture-openai\n", True, False),
            ({"CODEX_AUTH_JSON": auth, "OPENAI_API_KEY": "fixture-openai"}, {}, "", False, True),
            ({"CODEX_AUTH_JSON": base64.b64encode(auth.encode()).decode()}, {}, "", False, True),
            (
                {"ANTHROPIC_API_KEY": "env-value"},
                {"anthropic_api_key": "  file-value\n"},
                "ANTHROPIC_API_KEY=file-value\n",
                False,
                False,
            ),
            (
                {"CODEX_AUTH_JSON": "not-json", "OPENAI_API_KEY": "fixture-openai"},
                {},
                "OPENAI_API_KEY=fixture-openai\n",
                True,
                False,
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for i, (env, files, expected, login, has_auth) in enumerate(cases):
                with self.subTest(env=env.keys(), files=files.keys()):
                    home = Path(tmp) / str(i)
                    out, log, calls = self.apply(home, env, files)
                    self.assertEqual(out, expected)
                    self.assertEqual(bool(calls), login)
                    self.assertEqual((home / ".codex/auth.json").exists(), has_auth)
                    if has_auth:
                        self.assertEqual((home / ".codex/auth.json").read_text(), auth)
                    self.assertNotIn("fixture-openai", log)
                    self.assertNotIn("fixture-api-key", log)
                    self.assertEqual((home / "accounts.env").stat().st_mode & 0o777, 0o600)
                    self.assertEqual(json.loads((home / ".claude.json").read_text())["hasCompletedOnboarding"], True)
                    self.assertIn("Fixture instructions.", (home / ".codex/AGENTS.md").read_text())

    def test_opencode_endpoint_is_written_beside_what_is_there_and_taken_away(self):
        endpoint = {
            "SANDBOX_OPENCODE_BASE_URL": "http://endpoint.example/v1",
            "SANDBOX_OPENCODE_MODEL": "fixture-model",
            "SANDBOX_OPENCODE_EFFORT": "low",
            "SANDBOX_OPENCODE_CONTEXT": "64000",
            "SANDBOX_AUTONOMOUS": "1",
        }
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            stored = home / ".config/opencode/opencode.json"
            stored.parent.mkdir(parents=True)
            stored.write_text(json.dumps({"mcp": {"servers": {"pc": {"type": "local"}}}, "model": "mine/model"}))
            out, log, _calls = self.apply(home, endpoint, {"opencode_endpoint_key": "fixture-endpoint-key\n"})
            document = json.loads(stored.read_text())
            provider = document["providers"]["sandbox"]
            model = provider["models"]["fixture-model"]
            self.assertEqual(out, "OPENCODE_ENDPOINT_KEY=fixture-endpoint-key\nIS_SANDBOX=1\n")
            self.assertNotIn("fixture-endpoint-key", log + stored.read_text())
            self.assertIn("OpenCode: endpoint http://endpoint.example/v1 attached, model fixture-model", log)
            self.assertEqual((document["model"], document["autoupdate"]), ("sandbox/fixture-model", False))
            self.assertEqual(provider["settings"]["baseURL"], "http://endpoint.example/v1")
            self.assertEqual(provider["settings"]["apiKey"], "{env:OPENCODE_ENDPOINT_KEY}")
            self.assertEqual(model["limit"], {"context": 64000, "output": 16000})
            self.assertEqual(model["options"], {"reasoningEffort": "low"})
            self.assertEqual(document["permissions"], [{"action": "*", "resource": "*", "effect": "allow"}])
            self.assertEqual(document["mcp"], {"servers": {"pc": {"type": "local"}}})
            deny = {"action": "provider.use", "resource": "*", "effect": "deny"}
            only = {"action": "provider.use", "resource": "sandbox", "effect": "allow"}
            self.assertEqual(document["policies"], [deny, only])
            mine = {"action": "tool.use", "resource": "websearch", "effect": "deny"}
            other = {"action": "provider.use", "resource": "elsewhere", "effect": "allow"}
            stored.write_text(json.dumps({**document, "policies": [other, mine]}))
            self.assertIn("Fixture instructions.", (home / ".config/opencode/AGENTS.md").read_text())
            out, log, _calls = self.apply(home, {"SANDBOX_AUTONOMOUS": "0"})
            document = json.loads(stored.read_text())
            self.assertEqual((out, set(document)), ("", {"mcp", "autoupdate", "policies"}))
            self.assertEqual(document["policies"], [deny, mine])
            self.assertIn("OpenCode: no endpoint attached", log)

    def test_opencode_report_asks_the_endpoint_for_its_models(self):
        from sandboxd import account_report

        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "SANDBOX_OPENCODE_BASE_URL": "http://endpoint.example/v1"}
            with patch.dict(os.environ, {**env, "SANDBOX_OPENCODE_MODEL": "fixture-model"}, clear=True):
                config = accounts.Config.from_env()
            asked = []

            def models(base_url, key, timeout=5):
                asked.append((base_url, key))
                return ["fixture-model", "other-model"], None

            version = subprocess.CompletedProcess([], 0, "opencode v2.9.1", "")
            with (
                patch.object(account_report, "endpoint_models", models),
                patch("sandboxd.account_report.subprocess.run", return_value=version),
            ):
                report = account_report.opencode_report(config, lambda unused_config, name: "fixture-key")
                unreachable = lambda base_url, key, timeout=5: ([], "timed out")
                with patch.object(account_report, "endpoint_models", unreachable):
                    silent = account_report.opencode_report(config, lambda unused_config, name: None)
                nothing = account_report.opencode_report(replace(config, opencode_base_url=""), lambda *unused: None)
            self.assertEqual(asked, [("http://endpoint.example/v1", "fixture-key")])
            self.assertEqual((report["version"], report["method"], report["source"]), ("2.9.1", "endpoint", "admin"))
            self.assertEqual((report["logged_in"], report["auth"]), (True, "the endpoint answers: 2 models"))
            self.assertEqual([model["model"] for model in report["models"]], ["fixture-model", "other-model"])
            self.assertEqual((report["model"], report["base_url"]), ("fixture-model", "http://endpoint.example/v1"))
            self.assertEqual((silent["logged_in"], silent["auth"]), (False, "the endpoint does not answer (timed out)"))
            self.assertEqual((nothing["method"], nothing["logged_in"], nothing["auth"]), ("none", False, None))

    def test_models_effort_autonomous_and_renewed_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.apply(
                home,
                {
                    "SANDBOX_AUTONOMOUS": "1",
                    "SANDBOX_CLAUDE_MODEL": "fixture-claude",
                    "SANDBOX_CODEX_MODEL": "fixture-codex",
                    "SANDBOX_CLAUDE_EFFORT": "high",
                    "SANDBOX_CODEX_EFFORT": "low",
                    "CODEX_AUTH_JSON": '{"tokens": {"refresh_token":"old"}}',
                },
            )
            settings = json.loads((home / ".claude/settings.json").read_text())
            self.assertEqual(settings["permissions"]["defaultMode"], "bypassPermissions")
            self.assertEqual((settings["model"], settings["effortLevel"]), ("fixture-claude", "high"))
            codex = tomllib.loads((home / ".codex/config.toml").read_text())
            self.assertEqual((codex["model"], codex["model_reasoning_effort"]), ("fixture-codex", "low"))
            self.assertEqual((codex["approval_policy"], codex["sandbox_mode"]), ("never", "danger-full-access"))
            renewed = '{"tokens":{"refresh_token":"new"}}'
            (home / ".codex/auth.json").write_text(renewed)
            out, _, calls = self.apply(home, {"CODEX_AUTH_JSON": '{"tokens":{"refresh_token":"old"}}'})
            self.assertEqual(out, "")
            self.assertFalse(calls)
            self.assertEqual((home / ".codex/auth.json").read_text(), renewed)
            settings = json.loads((home / ".claude/settings.json").read_text())
            self.assertNotIn("defaultMode", settings["permissions"])
            self.assertNotIn("effortLevel", settings)
            codex = tomllib.loads((home / ".codex/config.toml").read_text())
            self.assertNotIn("approval_policy", codex)
            self.assertNotIn("sandbox_mode", codex)
            self.assertNotIn("model_reasoning_effort", codex)

    def test_settings_of_the_accounts_folder_win_over_the_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            stored = {"autonomous": False, "claude": {"model": "claude-stored", "effort": "max"}, "codex": {}}
            env = {"SANDBOX_AUTONOMOUS": "1", "SANDBOX_CLAUDE_MODEL": "claude-env", "SANDBOX_CODEX_EFFORT": "low"}
            self.apply(home, env, {"settings.json": json.dumps(stored)})
            settings = json.loads((home / ".claude/settings.json").read_text())
            self.assertEqual((settings["model"], settings["effortLevel"]), ("claude-stored", "max"))
            self.assertNotIn("defaultMode", settings["permissions"])
            codex = tomllib.loads((home / ".codex/config.toml").read_text())
            self.assertEqual(codex["model"], "gpt-6.2-sol")
            self.assertNotIn("model_reasoning_effort", codex)
            self.assertNotIn("approval_policy", codex)

    def test_status_names_the_admin_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            secrets = home / "secrets"
            secrets.mkdir()
            (secrets / "anthropic_api_key").write_text("fixture-key\n")
            (secrets / "openai_api_key").write_text("fixture-openai\n")
            (secrets / "settings.json").write_text('{"claude": {"model": "claude-stored"}}')
            with patch.dict(os.environ, {"HOME": str(home)}, clear=True):
                config = replace(accounts.Config.from_env(), secrets_dir=secrets)
            with (
                patch("sandboxd.accounts.subprocess.run") as run,
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                self.assertEqual(accounts.serve(config, ["status"]), 0)
            run.assert_not_called()
            lines = stdout.getvalue().splitlines()
            self.assertEqual(lines[0], "Claude Code: API key set in the admin settings")
            self.assertEqual(lines[1], "Codex: API key set in the admin settings")
            self.assertEqual(lines[2], "Unattended (no permission prompts): yes")
            self.assertIn("Claude Code claude-stored (default effort)", lines[3])

    def test_status_json_reports_each_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            (home / ".claude/.credentials.json").write_text("{}")
            offered = [{"value": "claude-next", "label": "Next", "description": "Newest"}]
            (home / ".claude.json").write_text(json.dumps({"additionalModelOptionsCache": offered}))
            (home / ".codex").mkdir()
            claims = {"email": "user@example.com", "auth_time": 1796000000}
            claims["https://api.openai.com/auth"] = {"chatgpt_plan_type": "pro"}
            payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            auth = {"auth_mode": "chatgpt", "tokens": {"id_token": f"h.{payload}.s"}, "last_refresh": "2026-12-01"}
            (home / ".codex/auth.json").write_text(json.dumps(auth))
            models = [
                {"slug": "gpt-b", "priority": 2},
                {"slug": "gpt-hidden", "priority": 0, "visibility": "hide"},
                {"slug": "gpt-a", "display_name": "GPT A", "priority": 1},
            ]
            (home / ".codex/models_cache.json").write_text(json.dumps({"models": models}))
            with patch.dict(os.environ, {"HOME": str(home)}, clear=True):
                config = replace(accounts.Config.from_env(), secrets_dir=home / "secrets")
            answers = {
                ("claude", "--version"): "2.1.400 (Claude Code)",
                ("claude", "auth", "status"): json.dumps(
                    {"loggedIn": True, "email": "user@example.com", "subscriptionType": "max"}
                ),
                (config.codex_bin, "--version"): "codex-cli 0.180.0",
                (config.codex_bin, "login", "status"): "Logged in using ChatGPT",
            }

            def run(command, **unused_options):
                return subprocess.CompletedProcess(command, 0, answers.get(tuple(command), ""), "")

            with (
                patch("sandboxd.account_report.subprocess.run", run),
                patch("sandboxd.accounts.subprocess.run", run),
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                self.assertEqual(accounts.serve(config, ["status", "--json"]), 0)
            report = json.loads(stdout.getvalue())
            claude, codex = report["agents"]["claude"], report["agents"]["codex"]
            self.assertEqual((claude["version"], claude["method"], claude["plan"]), ("2.1.400", "browser", "max"))
            self.assertEqual(claude["models"][0]["model"], "claude-next")
            self.assertEqual((codex["version"], codex["method"], codex["plan"]), ("0.180.0", "browser", "pro"))
            self.assertEqual((codex["email"], codex["logged_in"]), ("user@example.com", True))
            self.assertEqual([model["model"] for model in codex["models"]], ["gpt-a", "gpt-b"])
            self.assertEqual(report["lines"][1], "Codex: Logged in using ChatGPT")


class UsageTest(unittest.TestCase):
    def test_memory_missing_or_malformed_meminfo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            cg = path / "cg"
            cg.mkdir()
            config = replace(usage.Config.from_env(), proc=path, cg=cg)
            for contents in (None, b"MemTotal: broken kB\nMemAvailable: bad kB\n", b"MemTotal: \xff kB\n"):
                with self.subTest(contents=contents):
                    if contents is not None:
                        (path / "meminfo").write_bytes(contents)
                    self.assertEqual(usage.memory(config), {"mem": 0, "mem_limit": None})
                    (cg / "memory.current").write_text("123")
                    self.assertEqual(usage.memory(config), {"mem": 123, "mem_cache": 0, "mem_limit": None})
                    (cg / "memory.max").write_text("456")
                    self.assertEqual(usage.memory(config)["mem_limit"], 456)
                    (cg / "memory.current").unlink()
                    (cg / "memory.max").unlink()

    def test_cgroup_v2_and_proc_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            cg, proc = p / "cgroup", p / "proc"
            cg.mkdir()
            proc.mkdir()
            (proc / "net").mkdir()
            fixtures = {
                cg / "cpu.max": "150000 100000\n",
                cg / "cpu.stat": "usage_usec 234567\nuser_usec 7\ninvalid\nsystem_usec nope\n",
                cg / "memory.current": "4096\n",
                cg / "memory.max": "8192\n",
                cg / "memory.stat": "inactive_file 1024\nfile 2048\n",
                cg / "io.stat": "8:0 rbytes=12 wbytes=90 rios=3\n8:1 rbytes=30 wbytes=10\n",
                proc / "meminfo": "MemTotal: 100 kB\nMemAvailable: 60 kB\n",
                proc / "net/dev": "head\nhead\nlo: 100 0 0 0 0 0 0 0 200\neth0: 12 0 0 0 0 0 0 0 30\n",
            }
            for path, value in fixtures.items():
                path.write_text(value)
            config = replace(usage.Config.from_env(), cg=cg, proc=proc, page=4096)
            sampler = config
            self.assertEqual(usage.cpus_available(sampler), 1.5)
            self.assertEqual(usage.cpu_usec(sampler), 234567)
            self.assertEqual(usage.memory(sampler), {"mem": 3072, "mem_cache": 2048, "mem_limit": 8192})
            self.assertEqual(usage.io_bytes(sampler), (42, 100))
            self.assertEqual(usage.net_bytes(sampler), (12, 30))
            (cg / "memory.max").write_text("max\n")
            self.assertEqual(usage.memory(sampler)["mem_limit"], 102400)
            (cg / "memory.current").unlink()
            self.assertEqual(usage.memory(sampler), {"mem": 40960, "mem_limit": 102400})
            (cg / "cpu.max").write_text("max 100000\n")
            with patch("sandboxd.usage.os.sched_getaffinity", return_value={1, 3, 5}):
                self.assertEqual(usage.cpus_available(sampler), 3)
            (proc / "12").mkdir()
            fields = ["0"] * 22
            fields[11], fields[12], fields[21] = "7", "11", "3"
            (proc / "12/stat").write_text("12 (one ) name) " + " ".join(fields))
            (proc / "12/cmdline").write_text("test\0--flag\0")
            self.assertEqual(usage.processes(sampler), {12: ("one ) name", 18, 12288)})
            self.assertEqual(usage.cmdline(sampler, 12), "test --flag")


class LimitsTest(unittest.TestCase):
    def test_normalize_aliases_and_status_line(self):
        rate = {
            "five_hour": {"utilization": 0.27, "resetsAt": "1970-01-01T00:01:00Z"},
            "seven_day": {"used_percentage": 33, "resets_at": "not-a-date"},
        }
        expected = {
            "five_hour": {"used_pct": 27.0, "resets_at": 60.0, "window_min": 300},
            "seven_day": {"used_pct": 33.0, "resets_at": None, "window_min": 10080},
        }
        self.assertEqual(limits.normalize(rate), expected)
        self.assertEqual(limits.normalize({"five_hour": {"used": "not a number"}, "seven_day": []}), {})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logs/limits.jsonl"
            with (
                patch(
                    "sys.stdin", io.StringIO(json.dumps({"model": {"display_name": "Fixture"}, "rate_limits": rate}))
                ),
                patch("sandboxd.limits.time.time", return_value=120),
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                limits.statusline(limits.Config(path))
            self.assertEqual(stdout.getvalue(), "Fixture · 5h 27% · week 33%\n")
            self.assertEqual(
                json.loads(path.read_text()), {"t": 120, "agent": "claude", "source": "statusline", **expected}
            )


class LimitRefreshTest(unittest.TestCase):
    def test_claude_windows_come_from_the_usage_report_of_the_usage_command(self):
        from sandboxd import limit_refresh

        entries = [
            {"kind": "session", "percent": 1, "resets_at": "1970-01-01T00:01:00.492687+00:00"},
            {"kind": "weekly_all", "percent": 16, "resets_at": None},
            {"kind": "weekly_scoped", "percent": 90, "resets_at": "1970-01-01T00:02:00+00:00"},
            {"kind": "session"},
        ]
        report = {"type": "assistant", "usage_report": {"rate_limits": {"limits": entries}}}
        lines = ["not json", json.dumps({"type": "system"}), json.dumps(report), json.dumps({"type": "result"})]
        expected = {
            "five_hour": {"used_pct": 1.0, "resets_at": 60, "window_min": 300},
            "seven_day": {"used_pct": 16.0, "resets_at": None, "window_min": 10080},
        }
        self.assertEqual(limit_refresh.claude_windows(lines, limits.WINDOWS), expected)
        without = [json.dumps({"type": "assistant", "usage_report": {"session": {}}}), json.dumps({"type": "result"})]
        self.assertEqual(limit_refresh.claude_windows(without, limits.WINDOWS), {})

    def test_codex_windows_are_named_after_their_length(self):
        from sandboxd import limit_refresh

        answer = {
            "rateLimits": {
                "primary": {"usedPercent": 15, "windowDurationMins": 10080, "resetsAt": 1797718394},
                "secondary": {"usedPercent": 2, "windowDurationMins": 43200, "resetsAt": None},
            }
        }
        expected = {
            "seven_day": {"used_pct": 15.0, "resets_at": 1797718394, "window_min": 10080},
            "43200min": {"used_pct": 2.0, "resets_at": None, "window_min": 43200},
        }
        self.assertEqual(limit_refresh.codex_windows(answer, limits.WINDOWS), expected)
        unnamed = {"rateLimits": {"primary": {"usedPercent": 15, "windowDurationMins": None}, "secondary": None}}
        self.assertEqual(limit_refresh.codex_windows(unnamed, limits.WINDOWS), {})
        self.assertEqual(limit_refresh.codex_windows({}, limits.WINDOWS), {})

    def test_an_app_server_answer_is_found_among_notifications_and_an_error_is_raised(self):
        from sandboxd import limit_refresh

        written = io.StringIO()
        notification = json.dumps({"method": "remoteControl/status/changed", "params": {}})
        answer = json.dumps({"id": 2, "result": {"rateLimits": {}}})
        got = limit_refresh.exchange(written, io.StringIO(f"{notification}\n{answer}\n"), 2, "account/rateLimits/read")
        self.assertEqual(got, {"rateLimits": {}})
        self.assertEqual(
            json.loads(written.getvalue()), {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"}
        )
        refused = json.dumps({"id": 2, "error": {"code": -32600, "message": "chatgpt authentication required"}})
        with self.assertRaisesRegex(RuntimeError, "chatgpt authentication required"):
            limit_refresh.exchange(io.StringIO(), io.StringIO(refused + "\n"), 2, "account/rateLimits/read")
        with self.assertRaisesRegex(RuntimeError, "it ended before answering initialize"):
            limit_refresh.exchange(io.StringIO(), io.StringIO(""), 1, "initialize", {"clientInfo": {}})

    def test_refresh_records_what_each_agent_answers_and_says_why_one_did_not(self):
        usage = {"usage_report": {"rate_limits": {"limits": [{"kind": "session", "percent": 40, "resets_at": None}]}}}
        five_hour = {"used_pct": 40.0, "resets_at": None, "window_min": 300}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logs/limits.jsonl"
            with (
                patch("sandboxd.limit_refresh.ask_claude", return_value=[json.dumps(usage)]),
                patch("sandboxd.limit_refresh.ask_codex", side_effect=RuntimeError("authentication required.")),
                patch("sandboxd.limits.time.time", return_value=120),
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                self.assertEqual(limits.refresh(limits.Config(path), []), 0)
                self.assertEqual(limits.refresh(limits.Config(path), ["opencode"]), 2)
            report = json.loads(stdout.getvalue().splitlines()[0])
            sentence = "Codex did not give its limits: authentication required."
            self.assertEqual(report["agents"]["claude"], {"windows": {"five_hour": five_hour}, "error": None})
            self.assertEqual(report["agents"]["codex"], {"windows": {}, "error": sentence})
            recorded = {"t": 120, "agent": "claude", "source": "refresh", "five_hour": five_hour}
            self.assertEqual([json.loads(line) for line in path.read_text().splitlines()], [recorded])
            self.assertEqual(stdout.getvalue().splitlines()[1], "sandbox-limits: opencode is not one of claude, codex")


class RecorderTest(unittest.TestCase):
    def test_prune_keeps_the_newest_segment_even_over_budget(self):
        from sandboxd import recorder

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i in range(3):
                segment = folder / f"watch-{i}.mp4"
                segment.write_bytes(b"1234")
                os.utime(segment, (100 + i, 100 + i))
            r = replace(recorder.Config.from_env(), dir=folder, keep=5)
            recorder.prune(r)
            self.assertEqual([p.name for p in folder.iterdir()], ["watch-2.mp4"])
            recorder.prune(replace(r, keep=0))
            self.assertEqual([p.name for p in folder.iterdir()], ["watch-2.mp4"])


class ExecTraceTest(unittest.TestCase):
    def test_datagram_shape_redaction_and_length(self):
        from sandboxd.exectrace import parse_datagram, ARG_LIMIT

        def redact(text):
            return text.replace("fixture-secret", "<redacted>")

        self.assertIsNone(parse_datagram(b"bad", 1, redact))
        self.assertIsNone(parse_datagram(b"1 2 3\n/\ncommand", 1, redact))
        with patch("sandboxd.exectrace.time.time", return_value=100.1234):
            record = parse_datagram(b"7 2 1000\n/work\ncommand\0fixture-secret\0", 1, redact)
            long = parse_datagram(b"7 2 1000\n/\n" + b"x" * (ARG_LIMIT + 2), 1, redact)
        self.assertEqual(
            record, {"t": 100.123, "pid": 7, "ppid": 2, "uid": 1000, "cwd": "/work", "cmd": "command <redacted>"}
        )
        self.assertEqual(long["cmd"], "x" * ARG_LIMIT)
        self.assertEqual(long["chars"], ARG_LIMIT + 2)

    def test_rotation_keeps_three_previous_files(self):
        from sandboxd.exectrace import Config, rotate

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "exec.jsonl"
            for suffix, content in (("", "new"), (".1", "older"), (".2", "old"), (".3", "oldest")):
                Path(str(out) + suffix).write_text(content)
            rotate(Config(str(Path(tmp) / "exec.sock"), out))
            self.assertFalse(out.exists())
            self.assertEqual([Path(str(out) + f".{i}").read_text() for i in (1, 2, 3)], ["new", "older", "old"])
