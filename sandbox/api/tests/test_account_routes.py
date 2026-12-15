"""Exercise the accounts endpoints with a SQLite database and a simulated launcher."""

import json
import socket
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, col, select

from sandboxapi.app import create_app
from sandboxapi.configuration import Settings
from sandboxapi.context import Context
from sandboxapi.models.audit import Audit

CSRF = {"X-Requested-With": "sandbox-admin"}
KEY = "sk-ant-api03-" + "k" * 30
LOGIN = "0123456789abcdef"
SESSION = "aa136373-d463-4ebf-b05a-0d1426fce718"
CODEX_MODELS = [
    {"model": "gpt-top", "priority": 1, "description": "Most capable"},
    {"model": "gpt-6.2-sol", "priority": 2},
]
REPORT = {
    "agents": {
        "claude": {"version": "2.1.300", "method": "none", "model": None, "models": []},
        "codex": {"version": "0.174.0", "method": "browser", "model": None, "models": CODEX_MODELS},
    },
    "lines": [],
}
ENDPOINT = "http://endpoint.example/v1"
ENDPOINT_KEY = "fixture-endpoint-key"
OPENCODE = {
    "version": "2.4.1",
    "method": "endpoint",
    "source": "admin",
    "logged_in": True,
    "auth": "the endpoint answers: 2 models",
    "model": "fixture-model",
    "effort": None,
    "models": [
        {"model": "fixture-model", "label": None, "description": None},
        {"model": "fixture-other", "label": None, "description": None},
    ],
    "base_url": ENDPOINT,
}
LIMITS = {
    "agents": {
        "claude": {"windows": {"five_hour": {"used_pct": 40.0, "resets_at": None, "window_min": 300}}, "error": None},
        "codex": {"windows": {}, "error": "Codex reported no subscription limits."},
    }
}
DEPLOYMENT = {
    "image": "owner/agent-sandbox:1.8.0-cpu",
    "compose_files": ["/srv/pcctl/sandbox/compose.yaml", "/srv/pcctl/sandbox/compose.local.yaml"],
    "folder": "/srv/pcctl/sandbox",
}


def local_sockets() -> bool:
    """Check whether the test runner permits the local TestClient wakeup socket."""
    try:
        first, second = socket.socketpair()
        with first, second:
            first.send(b"x")
            return second.recv(1) == b"x"
    except OSError:
        return False


@unittest.skipUnless(local_sockets(), "local socketpair unavailable")
class AccountRoutesTest(unittest.TestCase):
    """Sign in as admin and change the accounts folder of a disposable deployment."""

    def setUp(self) -> None:
        """Create the deployment, the fake launcher and a signed-in client."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.config = Settings(
            "sqlite://",
            "fixture-secret",
            root / "password",
            root / "legacy",
            root / "gateway",
            root / "nginx/map",
            prices=root / "prices.json",
            accounts=root / "accounts",
            launcher_url="http://launcher.test:8767",
            control_token_file=root / "control_token",
        )
        self.config.admin_password.write_text("fixture-password")
        self.config.legacy_keys.write_text("")
        self.config.control_token_file.write_text("fixture-control-token\n")
        self.launcher: list[httpx.Request] = []
        self.login_state = "running"
        self.reachable = True
        self.logout = True
        self.report = REPORT

        def launcher(request: httpx.Request) -> httpx.Response:
            if not self.reachable:
                raise httpx.ConnectError("refused", request=request)
            self.launcher.append(request)
            if request.headers.get("authorization") != "Bearer fixture-control-token":
                return httpx.Response(401, json={"error": "unauthorized"})
            path = request.url.path
            if path == "/accounts/status":
                lines = ["Claude Code: no account", "Codex: Not logged in"]
                return httpx.Response(200, json={"lines": lines, "report": self.report, "deployment": DEPLOYMENT})
            if path == "/accounts/login" and request.method == "POST":
                if json.loads(request.content)["agent"] == "codex":
                    return httpx.Response(409, json={"error": "a login of codex is already running"})
                return httpx.Response(200, json={"id": LOGIN})
            if path == "/accounts/logout" and request.method == "POST" and self.logout:
                return httpx.Response(200, json={"ok": True})
            if path == "/accounts/limits" and request.method == "POST" and self.logout:
                return httpx.Response(200, json=LIMITS)
            if path == f"/accounts/login/{LOGIN}" and request.method == "GET":
                view = {"agent": "claude", "state": self.login_state, "output": "", "url": None, "code": None}
                return httpx.Response(200, json={**view, "exit": 0 if self.login_state == "succeeded" else None})
            if path == f"/accounts/login/{LOGIN}" and request.method == "DELETE":
                self.login_state = "cancelled"
                return httpx.Response(200, json={"ok": True})
            if path == f"/accounts/login/{LOGIN}/input":
                return httpx.Response(200, json={"ok": True})
            if path == "/sessions/stop" and request.method == "POST":
                sid = json.loads(request.content)["session"]
                if sid != SESSION:
                    return httpx.Response(409, json={"error": f"the session {sid} has no running container of its own"})
                return httpx.Response(200, json={"session": sid, "stopping": ["s-" + sid]})
            return httpx.Response(404, json={"error": "not found"})

        app = create_app(
            self.config,
            httpx.MockTransport(lambda request: httpx.Response(200, json=[])),
            httpx.MockTransport(launcher),
        )
        self.state: Context = app.state.context
        SQLModel.metadata.create_all(self.state.db.engine)
        self.client = self.enterContext(TestClient(app, base_url="https://testserver"))
        response = self.client.post("/api/auth/login", json={"username": "admin", "password": "fixture-password"})
        self.assertEqual(response.status_code, 200)

    def audit(self) -> list[tuple[str, str]]:
        """List the accounts audit rows, oldest first."""
        with self.state.db.session() as session:
            rows = session.exec(select(Audit).where(col(Audit.action).startswith("accounts."))).all()
            return [(row.action, row.target) for row in rows]

    def test_updates_suggest_the_image_the_agents_and_the_models(self) -> None:
        from sandboxapi.software_updates import Upstream

        tags = ("1.9.0-cpu", "1.9.0-cuda", "1.8.0-cpu", "cpu")
        self.state.upstream.upstream = Upstream("2.1.300", "2.1.310", "0.174.0", tags)
        self.state.upstream.checked, self.state.upstream.image = time.time(), DEPLOYMENT["image"]
        shown = self.client.get("/api/admin/updates").json()
        self.assertEqual(
            [(item["name"], item["installed"], item["available"], item["update"]) for item in shown["software"]],
            [
                ("Sandbox image", "owner/agent-sandbox:1.8.0-cpu", "1.9.0-cpu", True),
                ("Claude Code", "2.1.300", "2.1.310", True),
                ("Codex", "0.174.0", "0.174.0", False),
                ("OpenCode", None, None, False),
            ],
        )
        kinds = [(item["kind"], item.get("model")) for item in shown["suggestions"]]
        self.assertEqual(kinds, [("image", None), ("agent", None), ("model", "gpt-top")])
        self.assertEqual(
            shown["suggestions"][0]["command"],
            "cd /srv/pcctl/sandbox && git pull && docker compose -f compose.yaml -f compose.local.yaml pull"
            " && docker compose -f compose.yaml -f compose.local.yaml up -d",
        )
        body = {"agent": "codex", "model": "gpt-top"}
        self.assertEqual(self.client.post("/api/admin/updates/dismiss", json=body).status_code, 403)
        dismissed = self.client.post("/api/admin/updates/dismiss", json=body, headers=CSRF).json()
        self.assertEqual([item["kind"] for item in dismissed["suggestions"]], ["image", "agent"])
        self.assertIn("gpt-top", (self.config.accounts / "dismissed-models.json").read_text())
        for agent in ("x", "opencode"):
            body = {"agent": agent, "model": "m"}
            refused = self.client.post("/api/admin/updates/dismiss", json=body, headers=CSRF)
            self.assertEqual(refused.status_code, 422)

    def test_updates_list_opencode_within_its_major_version(self) -> None:
        from sandboxapi.software_updates import Upstream

        self.report = {"agents": {**REPORT["agents"], "opencode": OPENCODE}, "lines": []}
        published = ("3.0.0", "2.4.5", "2.4.1", "1.19.6")
        self.state.upstream.upstream = Upstream("2.1.300", "2.1.300", "0.174.0", opencode=published)
        self.state.upstream.checked, self.state.upstream.image = time.time(), DEPLOYMENT["image"]
        shown = self.client.get("/api/admin/updates").json()
        opencode = {"name": "OpenCode", "installed": "2.4.1", "available": "2.4.5", "update": True}
        self.assertEqual(shown["software"][-1], opencode)
        suggested = [item for item in shown["suggestions"] if item["agent"] == "opencode"]
        self.assertEqual([(item["kind"], item["title"]) for item in suggested], [("agent", "OpenCode 2.4.5 is out")])
        self.assertIn('"opencode": "2.4.5" in manifest.json', suggested[0]["detail"])

    def test_signed_in_only_and_changes_need_csrf(self) -> None:
        anonymous = TestClient(self.client.app, base_url="https://testserver")
        self.assertEqual(anonymous.get("/api/admin/accounts").status_code, 401)
        self.assertEqual(self.client.put("/api/admin/accounts", json={"autonomous": False}).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/accounts/claude/login").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/accounts/claude/logout").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/accounts/limits/refresh").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/admin/accounts/logins/{LOGIN}").status_code, 403)
        self.assertEqual(self.audit(), [])

    def test_show_and_change_without_ever_returning_a_secret(self) -> None:
        shown = self.client.get("/api/admin/accounts").json()
        self.assertEqual(shown["status"], ["Claude Code: no account", "Codex: Not logged in"])
        codex = [(choice["model"], choice["offered"]) for choice in shown["agents"]["codex"]["choices"]]
        self.assertEqual(codex[:3], [("gpt-top", True), ("gpt-6.2-sol", True), ("gpt-6.2-astra", False)])
        self.assertEqual(shown["agents"]["claude"]["choices"][1]["model"], "claude-opus-5-5")
        self.assertIsNone(shown["status_error"])
        self.assertEqual(shown["agents"]["claude"]["model"], "claude-opus-5-5")
        body = {"claude": {"login": "api-key", "effort": "high", "secrets": {"anthropic_api_key": KEY}}}
        response = self.client.put("/api/admin/accounts", json=body, headers=CSRF)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(KEY, response.text)
        claude = response.json()["agents"]["claude"]
        self.assertEqual((claude["login"], claude["effort"]), ("api-key", "high"))
        self.assertEqual(claude["secrets"]["anthropic_api_key"], {"set": True, "hint": "…kkkk"})
        self.assertEqual(claude["secrets"]["claude_code_oauth_token"], {"set": False, "hint": None})
        self.assertEqual((self.config.accounts / "anthropic_api_key").read_text().strip(), KEY)
        self.assertNotIn(KEY, self.client.get("/api/admin/accounts").text)
        cleared = {"claude": {"login": "none", "secrets": {"anthropic_api_key": ""}}}
        self.assertEqual(self.client.put("/api/admin/accounts", json=cleared, headers=CSRF).status_code, 200)
        self.assertFalse((self.config.accounts / "anthropic_api_key").exists())
        self.assertEqual(
            self.audit(),
            [
                ("accounts.updated", "claude.login, claude.effort, claude.anthropic_api_key"),
                ("accounts.updated", "claude.login, claude.anthropic_api_key"),
            ],
        )
        with self.state.db.session() as session:
            self.assertFalse([row for row in session.exec(select(Audit)) if KEY in row.target])

    def test_opencode_takes_an_endpoint_and_its_models_come_from_the_report(self) -> None:
        shown = self.client.get("/api/admin/accounts").json()
        self.assertEqual(
            shown["agents"]["opencode"],
            {
                "login": "none",
                "model": "",
                "effort": "",
                "base_url": "",
                "context": 131072,
                "secrets": {"opencode_endpoint_key": {"set": False, "hint": None}},
                "choices": [],
            },
        )
        self.assertNotIn("base_url", shown["agents"]["claude"])
        self.assertNotIn("context", shown["agents"]["codex"])
        self.report = {"agents": {**REPORT["agents"], "opencode": OPENCODE}, "lines": []}
        endpoint = {"login": "endpoint", "base_url": ENDPOINT, "model": "fixture-stored", "context": 65536}
        body = {"opencode": {**endpoint, "secrets": {"opencode_endpoint_key": ENDPOINT_KEY}}}
        response = self.client.put("/api/admin/accounts", json=body, headers=CSRF)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(ENDPOINT_KEY, response.text)
        opencode = response.json()["agents"]["opencode"]
        self.assertEqual({name: opencode[name] for name in endpoint}, endpoint)
        self.assertEqual(opencode["secrets"], {"opencode_endpoint_key": {"set": True, "hint": "…-key"}})
        self.assertEqual(
            opencode["choices"],
            [
                {"model": "fixture-model", "label": None, "description": None, "offered": True},
                {"model": "fixture-other", "label": None, "description": None, "offered": True},
            ],
        )
        self.assertEqual(response.json()["report"]["agents"]["opencode"]["base_url"], ENDPOINT)
        self.assertEqual((self.config.accounts / "opencode_endpoint_key").read_text().strip(), ENDPOINT_KEY)
        cleared = self.client.put("/api/admin/accounts", json={"opencode": {"login": "none"}}, headers=CSRF)
        self.assertEqual(cleared.json()["agents"]["opencode"]["secrets"]["opencode_endpoint_key"]["set"], False)
        self.assertEqual(cleared.json()["agents"]["opencode"]["base_url"], ENDPOINT)
        fields = "opencode.login, opencode.model, opencode.base_url, opencode.context, opencode.opencode_endpoint_key"
        self.assertEqual(
            self.audit(),
            [("accounts.updated", fields), ("accounts.updated", "opencode.login, opencode.opencode_endpoint_key")],
        )
        with self.state.db.session() as session:
            self.assertFalse([row for row in session.exec(select(Audit)) if ENDPOINT_KEY in row.target])

    def test_opencode_has_no_browser_login(self) -> None:
        refused = self.client.post("/api/admin/accounts/opencode/login", headers=CSRF)
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(
            refused.json(), {"detail": "OpenCode has no browser login: it uses the endpoint set in its account."}
        )
        self.assertEqual([request.url.path for request in self.launcher], [])
        self.assertEqual(self.audit(), [])

    def test_refusals_are_one_sentence(self) -> None:
        for body, message in (
            ({"claude": {"login": "api-key"}}, "Claude Code: the API key login needs an Anthropic API key."),
            ({"codex": {"effort": "extreme"}}, "Codex: the effort must be one of low, medium, high, xhigh, max."),
            (
                {"claude": {"secrets": {"anthropic_api_key": "nope"}}},
                "The Anthropic API key does not have the expected format.",
            ),
            ({"other": {}}, "Unknown field other."),
            (
                {"opencode": {"login": "endpoint", "model": "fixture-model"}},
                "OpenCode: the endpoint login needs a base URL.",
            ),
            ({"opencode": {"login": "endpoint", "base_url": ENDPOINT}}, "OpenCode: the endpoint login needs a model."),
            ({"opencode": {"login": "api-key"}}, "Opencode.login must be one of endpoint, none."),
            ({"claude": {"login": "endpoint"}}, "Claude.login must be one of subscription, api-key, none."),
            ({"codex": {"base_url": ENDPOINT}}, "Unknown field codex.base_url."),
            (
                {"opencode": {"base_url": "endpoint.example"}},
                "OpenCode: the base URL must start with http:// or https:// and be at most 300 characters.",
            ),
            (
                {"opencode": {"context": 512}},
                "OpenCode: the context window must be between 1024 and 4000000 tokens.",
            ),
            (
                {"opencode": {"login": "endpoint", "secrets": {"opencode_endpoint_key": "two words"}}},
                "The OpenCode endpoint key must be at most 500 characters without whitespace.",
            ),
        ):
            with self.subTest(body=body):
                response = self.client.put("/api/admin/accounts", json=body, headers=CSRF)
                self.assertEqual((response.status_code, response.json()), (422, {"detail": message}))
        self.assertFalse(self.config.accounts.exists())

    def test_logins_are_forwarded_and_audited_once(self) -> None:
        started = self.client.post("/api/admin/accounts/claude/login", headers=CSRF)
        self.assertEqual(started.json(), {"id": LOGIN})
        refused = self.client.post("/api/admin/accounts/codex/login", headers=CSRF)
        self.assertEqual(
            (refused.status_code, refused.json()["detail"]),
            (409, "The launcher answered: a login of codex is already running."),
        )
        self.assertEqual(self.client.post("/api/admin/accounts/other/login", headers=CSRF).status_code, 422)
        self.assertEqual(self.client.get(f"/api/admin/accounts/logins/{LOGIN}").json()["state"], "running")
        typed = self.client.post(
            f"/api/admin/accounts/logins/{LOGIN}/input", json={"text": "fixture-code#s"}, headers=CSRF
        )
        self.assertEqual(typed.json(), {"ok": True})
        self.assertEqual(json.loads(self.launcher[-1].content), {"text": "fixture-code#s"})
        two_lines = self.client.post(f"/api/admin/accounts/logins/{LOGIN}/input", json={"text": "a\nb"}, headers=CSRF)
        self.assertEqual(two_lines.status_code, 422)
        self.login_state = "succeeded"
        for unused_poll in range(2):
            self.assertEqual(self.client.get(f"/api/admin/accounts/logins/{LOGIN}").json()["exit"], 0)
        self.assertEqual(self.client.get("/api/admin/accounts/logins/..%2Fstatus").status_code, 404)
        self.assertTrue(all(r.headers["authorization"] == "Bearer fixture-control-token" for r in self.launcher))
        self.assertEqual(
            self.audit(), [("accounts.login_started", "claude"), ("accounts.login_finished", "claude succeeded")]
        )

    def test_logout_forgets_the_sandbox_login_and_the_stored_secrets(self) -> None:
        body = {"claude": {"login": "api-key", "secrets": {"anthropic_api_key": KEY}}}
        self.assertEqual(self.client.put("/api/admin/accounts", json=body, headers=CSRF).status_code, 200)
        left = self.client.post("/api/admin/accounts/claude/logout", headers=CSRF)
        self.assertEqual(left.status_code, 200, left.text)
        claude = left.json()["agents"]["claude"]
        self.assertEqual((claude["login"], claude["secrets"]["anthropic_api_key"]["set"]), ("none", False))
        self.assertFalse((self.config.accounts / "anthropic_api_key").exists())
        asked = [r for r in self.launcher if r.url.path == "/accounts/logout"]
        self.assertEqual([json.loads(r.content) for r in asked], [{"agent": "claude"}])
        self.assertEqual(
            self.audit()[1:],
            [("accounts.logged_out", "claude"), ("accounts.updated", "claude.login, claude.anthropic_api_key")],
        )
        refused = self.client.post("/api/admin/accounts/other/logout", headers=CSRF)
        self.assertEqual(
            (refused.status_code, refused.json()["detail"]), (422, "The agent must be one of claude, codex, opencode.")
        )

    def test_logout_of_opencode_keeps_its_endpoint_and_calls_no_launcher(self) -> None:
        endpoint = {"login": "endpoint", "base_url": ENDPOINT, "model": "fixture-model"}
        body = {"opencode": {**endpoint, "secrets": {"opencode_endpoint_key": ENDPOINT_KEY}}}
        self.assertEqual(self.client.put("/api/admin/accounts", json=body, headers=CSRF).status_code, 200)
        opencode = self.client.post("/api/admin/accounts/opencode/logout", headers=CSRF).json()["agents"]["opencode"]
        self.assertEqual(
            (opencode["login"], opencode["base_url"], opencode["model"]), ("none", ENDPOINT, "fixture-model")
        )
        self.assertFalse(opencode["secrets"]["opencode_endpoint_key"]["set"])
        self.assertFalse([r for r in self.launcher if r.url.path == "/accounts/logout"])
        self.assertEqual(self.audit()[1], ("accounts.logged_out", "opencode"))

    def test_refresh_asks_the_launcher_for_the_limits_and_changes_nothing_here(self) -> None:
        read = self.client.post("/api/admin/accounts/limits/refresh", headers=CSRF)
        self.assertEqual((read.status_code, read.json()), (200, LIMITS))
        asked = [r for r in self.launcher if r.url.path == "/accounts/limits"]
        self.assertEqual([(r.method, r.content) for r in asked], [("POST", b"")])
        self.logout = False
        older = self.client.post("/api/admin/accounts/limits/refresh", headers=CSRF)
        sentence = "The sandbox's launcher cannot read the limits: its image is older than this admin."
        self.assertEqual((older.status_code, older.json()["detail"]), (409, sentence))
        self.reachable = False
        self.assertEqual(self.client.post("/api/admin/accounts/limits/refresh", headers=CSRF).status_code, 502)
        self.assertEqual(self.audit(), [])

    def test_logout_changes_nothing_when_the_launcher_cannot_do_it(self) -> None:
        body = {"codex": {"login": "api-key", "secrets": {"openai_api_key": "sk-" + "k" * 30}}}
        self.assertEqual(self.client.put("/api/admin/accounts", json=body, headers=CSRF).status_code, 200)
        self.logout = False
        older = self.client.post("/api/admin/accounts/codex/logout", headers=CSRF)
        sentence = "The sandbox's launcher has no logout: its image is older than this admin."
        self.assertEqual((older.status_code, older.json()["detail"]), (409, sentence))
        self.reachable = False
        self.assertEqual(self.client.post("/api/admin/accounts/codex/logout", headers=CSRF).status_code, 502)
        self.assertTrue((self.config.accounts / "openai_api_key").exists())
        self.assertEqual(len(self.audit()), 1)

    def test_a_session_is_stopped_by_the_launcher_and_audited(self) -> None:
        """Forward the stop, keep the launcher's refusal and audit only what was stopped."""
        path = f"/api/admin/sessions/{SESSION}/stop"
        self.assertEqual(self.client.post(path).status_code, 403)
        response = self.client.post(path, headers=CSRF)
        self.assertEqual((response.status_code, response.json()["stopping"]), (200, ["s-" + SESSION]))
        refused = self.client.post(f"/api/admin/sessions/{SESSION[:-1]}0/stop", headers=CSRF)
        self.assertEqual(refused.status_code, 409)
        self.assertIn("no running container", refused.json()["detail"])
        self.assertEqual(self.client.post("/api/admin/sessions/other/stop", headers=CSRF).status_code, 422)
        with self.state.db.session() as session:
            rows = session.exec(select(Audit).where(Audit.action == "session.stopped")).all()
            self.assertEqual([row.target for row in rows], [SESSION])

    def test_a_cancelled_login_is_audited(self) -> None:
        self.client.post("/api/admin/accounts/claude/login", headers=CSRF)
        self.assertEqual(self.client.delete(f"/api/admin/accounts/logins/{LOGIN}", headers=CSRF).status_code, 204)
        self.assertEqual(self.audit()[-1], ("accounts.login_finished", "claude cancelled"))

    def test_an_unreachable_launcher(self) -> None:
        self.reachable = False
        shown = self.client.get("/api/admin/accounts")
        self.assertEqual(shown.status_code, 200)
        self.assertIsNone(shown.json()["status"])
        self.assertEqual(shown.json()["status_error"], "The launcher cannot be reached at http://launcher.test:8767.")
        started = self.client.post("/api/admin/accounts/claude/login", headers=CSRF)
        self.assertEqual(started.status_code, 502)
        self.assertEqual(started.json(), {"detail": "The launcher cannot be reached at http://launcher.test:8767."})
        self.reachable = True
        self.config.control_token_file.write_text("wrong-token\n")
        self.assertEqual(
            self.client.get(f"/api/admin/accounts/logins/{LOGIN}").json()["detail"],
            "The launcher refused the control token.",
        )
        self.assertEqual(self.audit(), [])
