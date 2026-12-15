"""One container per task: what the launcher asks Docker for, and how it keeps the logins in step."""

import sys
from dataclasses import replace
import json
import time
import os
import shutil
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sandbox/image/lib"))
from sandboxd.launcher import Config, Launcher
from sandboxd.launcher.containers import gpu_request, inspect, sweep_networks
from sandboxd.launcher.context import WorkerState
from sandboxd.launcher.logins import sync_logins
from sandboxd.launcher.workers import run_turn, start_session, stop


class FakeDocker:
    """Just enough of the Docker Engine API: containers created, started, listed; exec always succeeds."""

    state = None

    def reply(self, code, doc=None):
        self.status = code
        self.response = json.dumps(doc).encode() if doc is not None else b""

    def body(self):
        return json.loads(self.request_body) if self.request_body else None

    def do_GET(self):
        st, path = self.state, unquote(urlsplit(self.path).path)[len("/v1.45") :]
        if path == "/containers/json" and "com.docker.compose.service" in unquote(self.path):
            labels = {"com.docker.compose.project.working_dir": "/srv/checkout/sandbox"}
            return self.reply(200, [{"Id": "main-container", "Labels": labels}])
        if path == "/containers/json":
            return self.reply(
                200,
                [
                    {
                        "Labels": {"sandbox.worker.project": "sbx", "sandbox.worker.task": t},
                        "State": "running" if c["running"] else "exited",
                        "Status": "",
                        "Names": ["/" + n],
                    }
                    for n, (t, c) in st["containers"].items()
                ],
            )
        if path.startswith("/containers/") and path.endswith("/json"):
            name = path.split("/")[2]
            if name not in st["containers"]:
                return self.reply(404, {"message": "no such container"})
            c = st["containers"][name][1]
            return self.reply(
                200, {"State": {"Running": c["running"], "Status": "running" if c["running"] else "exited"}}
            )
        if path.startswith("/exec/"):
            return self.reply(200, {"Running": False, "ExitCode": 0})
        if path == "/networks":
            return self.reply(
                200,
                [
                    {
                        "Name": "sbx_s-cc136373d463",
                        "Labels": {
                            "sandbox.worker.project": "sbx",
                            "sandbox.worker.task": "s-cc136373-d463-4ebf-b05a-0d1426fce718",
                        },
                    }
                ],
            )
        if path.startswith("/networks/"):
            name = path.split("/")[2]
            if "_s-" in name and not any(n[1] and n[1].get("Name") == name for n in self.state["networks"]):
                return self.reply(404, {"message": "no such network"})
            return self.reply(200, {"Name": name})
        if path == "/version":
            return self.reply(200, {"Version": "29", "ApiVersion": "1.52"})
        self.reply(404, {"message": path})

    def do_POST(self):
        st, url = self.state, urlsplit(self.path)
        path, body = unquote(url.path)[len("/v1.45") :], self.body()
        if path == "/containers/create":
            name = url.query.split("=", 1)[1]
            st["containers"][name] = (body["Labels"]["sandbox.worker.task"], {"running": False, "body": body})
            st["created"].append(body)
            return self.reply(201, {"Id": name})
        if path.endswith("/start") and path.startswith("/containers/"):
            st["containers"][path.split("/")[2]][1]["running"] = True
            return self.reply(204)
        if path.endswith("/exec"):
            st["execs"].append(body["Cmd"])
            return self.reply(201, {"Id": "x%d" % len(st["execs"])})
        if path.startswith("/exec/"):
            if body and body.get("Detach") is False:  # a command's output: a binary stream, not JSON
                data = b"\x02\x00\x00\x00\x00\x00\x00\x08curl: (7"
                self.status = 200
                self.response = b""
                return self.wfile.write(data)
            return self.reply(200, {})
        if path.startswith("/networks/"):
            st["networks"].append((path, body))
            return self.reply(201 if path.endswith("/create") else 200, {})
        self.reply(404, {"message": path})


def _delete(self):
    path = unquote(urlsplit(self.path).path)[len("/v1.45") :]
    if path.startswith("/containers/"):
        self.state["containers"].pop(path.split("/")[2], None)
    else:
        self.state["networks"].append((path, "DELETE"))
    self.reply(204)


FakeDocker.do_DELETE = _delete


class FakeConnection:
    """An in-memory HTTP transport: DockerClient still serializes every actual request."""

    def __init__(self, path, timeout=60):
        self.path = path

    def request(self, method, path, data, headers):
        FakeDocker.state.setdefault("requests", []).append([method, path, data.decode() if data else None, headers])
        self.handler = FakeDocker()
        self.handler.path = path
        self.handler.request_body = data
        self.handler.wfile = BytesIO()
        getattr(self.handler, "do_" + method)()
        self.status = self.handler.status

    def getresponse(self):
        return self

    def read(self):
        return self.handler.response or self.handler.wfile.getvalue()

    def close(self):
        pass


class LauncherFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        sock = os.path.join(self.tmp, "docker.sock")
        FakeDocker.state = self.state = {"containers": {}, "created": [], "execs": [], "networks": []}
        transport = patch("sandboxd.launcher.docker.UnixConnection", FakeConnection)
        transport.start()
        self.addCleanup(transport.stop)
        self.tasks, self.workers, self.home = (os.path.join(self.tmp, n) for n in ("tasks", "workers", "home"))
        for d in (self.tasks, self.workers, os.path.join(self.home, ".claude"), os.path.join(self.home, ".codex")):
            os.makedirs(d)
        json.dump(
            {"oauthAccount": {"emailAddress": "a@b"}, "userID": "u", "projects": {"/home/agent/work/tasks/t-1": {}}},
            open(os.path.join(self.home, ".claude.json"), "w"),
        )
        json.dump(
            {"claudeAiOauth": {"expiresAt": 100, "refreshToken": "old"}},
            open(os.path.join(self.home, ".claude", ".credentials.json"), "w"),
        )
        json.dump(
            {"tokens": {"refresh_token": "r"}, "last_refresh": "2026-11-30T16:22:00Z"},
            open(os.path.join(self.home, ".codex", "auth.json"), "w"),
        )
        env = dict(
            DOCKER_SOCKET=sock,
            SANDBOX_PROJECT="sbx",
            SANDBOX_IMAGE="img:cpu",
            SANDBOX_LAUNCHER_TASKS=self.tasks,
            SANDBOX_LAUNCHER_WORKERS=self.workers,
            SANDBOX_LAUNCHER_HOME=self.home,
            SANDBOX_MAX_WORKERS="2",
            SANDBOX_WORKER_MEMORY="6g",
            SANDBOX_WORKER_CPUS="4",
            TZ="Europe/Rome",
            CLAUDE_CODE_OAUTH_TOKEN="",
            SANDBOX_AUTONOMOUS="1",
            SANDBOX_ACCOUNTS_DIR=os.path.join(self.tmp, "no-accounts"),
        )
        self.m = Launcher(
            replace(Config.from_env({**os.environ, **env}), uid=os.getuid(), gid=os.getgid(), start_timeout=5)
        )

    def task(self, tid):
        os.makedirs(os.path.join(self.tasks, tid))
        open(os.path.join(self.tasks, tid, "turn-1.prompt"), "w").write("hi")


class LauncherTest(LauncherFixture):
    def test_invalid_ids_fall_back_to_defaults(self):
        with patch("sys.stderr") as stderr:
            config = Config.from_env({"SANDBOX_UID": "0", "SANDBOX_GID": "65534"})
        self.assertEqual((config.uid, config.gid), (10001, 10001))
        messages = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("SANDBOX_UID", messages)
        self.assertIn("SANDBOX_GID", messages)

    def test_runtime_paths_follow_configured_uid_and_gid(self):
        from sandboxd.launcher.containers import create, ready

        self.assertEqual((Config.from_env({}).uid, Config.from_env({}).gid), (10001, 10001))
        state = Launcher(
            Config.from_env({"SANDBOX_UID": "12345", "SANDBOX_GID": "12346", "SANDBOX_PROJECT": self.m.config.project})
        )
        tid = "t-20261201-002731-fd9b"
        create(state, tid)
        body = self.state["created"][-1]
        self.assertEqual(
            body["HostConfig"]["Tmpfs"], {"/run/user/12345": "uid=12345,gid=12346,mode=0700", "/tmp": "mode=1777"}
        )
        self.assertEqual(body["Healthcheck"]["Test"], ["CMD-SHELL", "test -S /run/user/12345/pcctl/daemon.sock"])
        self.assertTrue(ready(state, tid))
        self.assertEqual(self.state["execs"][-1], ["test", "-S", "/run/user/12345/pcctl/daemon.sock"])
        create(state, "s-aa136373-d463-4ebf-b05a-0d1426fce718", "key")
        self.assertEqual(self.state["created"][-1]["HostConfig"]["Tmpfs"], body["HostConfig"]["Tmpfs"])

    def test_old_worker_home_gets_its_contents_back(self):
        from pathlib import Path
        from sandboxd.launcher.logins import prepare_home

        tid = "t-20261201-002731-fd9b"
        home = Path(self.workers) / tid
        home.mkdir()
        existing = home / "existing"
        existing.write_text("keep me")
        alias = home / "link"
        alias.symlink_to(existing)
        state = Launcher(replace(self.m.config, uid=os.getuid() + 1, gid=os.getgid() + 1))
        with patch("sandboxd.launcher.logins.os.chown") as chown:
            prepare_home(state, tid)
        chown.assert_any_call(existing, state.config.uid, state.config.gid, follow_symlinks=False)
        chown.assert_any_call(alias, state.config.uid, state.config.gid, follow_symlinks=False)
        self.assertEqual(existing.read_text(), "keep me")

    def test_worker_is_marked_starting_before_creation(self):
        from sandboxd.launcher.containers import create

        tid = "t-20261201-002731-fd9b"
        self.task(tid)

        def check_phase(state, worker_id, key):
            self.assertIs(state.running[worker_id], WorkerState.STARTING)
            create(state, worker_id, key)

        with patch("sandboxd.launcher.workers.create", side_effect=check_phase):
            run_turn(self.m, tid, 1)
        self.assertIs(self.m.running[tid], WorkerState.RUNNING)

    def test_a_task_gets_its_own_container_home_and_task_folder(self):
        tid = "t-20261201-002731-fd9b"
        self.task(tid)
        answer = run_turn(self.m, tid, 1)
        self.assertEqual(answer["container"], "sbx-task-20261201-002731-fd9b")
        body = self.state["created"][0]
        mounts = {m["Target"]: m for m in body["HostConfig"]["Mounts"]}
        self.assertEqual(mounts["/home/agent"]["Source"], "sbx_workers")
        self.assertEqual(mounts["/home/agent"]["VolumeOptions"]["Subpath"], tid)
        self.assertEqual(mounts[f"/home/agent/work/tasks/{tid}"]["Source"], "sbx_tasks")
        self.assertEqual(mounts[f"/home/agent/work/tasks/{tid}"]["VolumeOptions"]["Subpath"], tid)
        self.assertEqual(len(mounts), 2)  # no Docker socket, no other task, no bind
        self.assertNotIn("Binds", body["HostConfig"])
        self.assertEqual(body["HostConfig"]["NetworkMode"], "sbx_workers")
        self.assertEqual(body["HostConfig"]["Memory"], 6 << 30)
        self.assertEqual(body["HostConfig"]["NanoCpus"], 4 * 10**9)
        self.assertEqual(body["User"], "agent")
        self.assertIn("SANDBOX_MCP_LISTEN=", body["Env"])  # no gateway in a task's container
        self.assertIn("SANDBOX_AUTONOMOUS=1", body["Env"])
        self.assertEqual(
            self.state["execs"][-1], ["sandbox-run", "pcctl", "task-run", f"/home/agent/work/tasks/{tid}", "1"]
        )
        home = os.path.join(self.workers, tid)
        account = json.load(open(os.path.join(home, ".claude.json")))
        self.assertEqual(account["userID"], "u")
        self.assertNotIn("projects", account)  # nothing about the other tasks
        self.assertEqual(
            json.load(open(os.path.join(home, ".claude", ".credentials.json")))["claudeAiOauth"]["expiresAt"], 100
        )
        st = json.load(open(os.path.join(self.workers, ".launcher", tid + ".json")))
        self.assertEqual(st["last_turn"], 1)
        self.assertEqual(st["container"], answer["container"])

    def test_the_checkout_is_mounted_only_with_a_dev_source(self):
        for source, root in (("..", "/srv/checkout"), ("/opt/src", "/opt/src")):
            with self.subTest(source=source):
                self.state["created"].clear()
                self.m = Launcher(replace(self.m.config, dev_source=source))
                tid = "t-20261201-002731-ab0" + str(len(source))
                self.task(tid)
                run_turn(self.m, tid, 1)
                binds = [m for m in self.state["created"][0]["HostConfig"]["Mounts"] if m["Type"] == "bind"]
                self.assertEqual(
                    binds,
                    [
                        {"Type": "bind", "Source": f"{root}/pcctl", "Target": "/opt/pcctl/pcctl", "ReadOnly": True},
                        {
                            "Type": "bind",
                            "Source": f"{root}/sandbox/image/lib/sandboxd",
                            "Target": "/opt/sandbox/lib/sandboxd",
                            "ReadOnly": True,
                        },
                    ],
                )
        self.assertEqual(Config.from_env({"SANDBOX_DEV_SOURCE": " .. "}).dev_source, "..")
        self.assertEqual(Config.from_env({}).dev_source, "")

    def test_a_new_worker_reads_its_accounts_from_the_folder(self):
        folder = os.path.join(self.tmp, "accounts")
        os.makedirs(folder)
        settings = {"autonomous": False, "claude": {"login": "api-key", "model": "claude-fixture", "effort": "high"}}
        settings["opencode"] = {"login": "endpoint", "model": "fixture-model", "base_url": "http://endpoint.example/v1"}
        open(os.path.join(folder, "settings.json"), "w").write(json.dumps(settings))
        open(os.path.join(folder, "anthropic_api_key"), "w").write("sk-ant-fixture-one\n")
        open(os.path.join(folder, "opencode_endpoint_key"), "w").write("fixture-endpoint-key\n")
        open(os.path.join(folder, "openai_api_key"), "w").write("")
        self.m.config = replace(self.m.config, accounts=folder)
        first, second = "t-20261201-002731-a001", "t-20261201-002731-a002"
        self.task(first)
        run_turn(self.m, first, 1)
        env = self.state["created"][0]["Env"]
        for entry in (
            "ANTHROPIC_API_KEY=sk-ant-fixture-one",
            "SANDBOX_AUTONOMOUS=0",
            "SANDBOX_CLAUDE_MODEL=claude-fixture",
            "SANDBOX_CLAUDE_EFFORT=high",
            "SANDBOX_CODEX_MODEL=gpt-6.2-sol",
            "SANDBOX_CODEX_EFFORT=",
            "SANDBOX_OPENCODE_MODEL=fixture-model",
            "SANDBOX_OPENCODE_EFFORT=",
            "SANDBOX_OPENCODE_BASE_URL=http://endpoint.example/v1",
            "SANDBOX_OPENCODE_CONTEXT=131072",
            "OPENCODE_ENDPOINT_KEY=fixture-endpoint-key",
            "TZ=Europe/Rome",
        ):
            self.assertIn(entry, env)
        # the launcher's own (empty) token and SANDBOX_AUTONOMOUS=1 give way to the folder; an empty secret is not passed
        self.assertFalse(
            [e for e in env if e.startswith(("CLAUDE_CODE_OAUTH_TOKEN=", "OPENAI_API_KEY=", "SANDBOX_AUTONOMOUS=1"))]
        )
        open(os.path.join(folder, "anthropic_api_key"), "w").write("sk-ant-fixture-two\n")
        self.task(second)
        run_turn(self.m, second, 1)
        self.assertIn("ANTHROPIC_API_KEY=sk-ant-fixture-two", self.state["created"][1]["Env"])
        self.assertIn("ANTHROPIC_API_KEY=sk-ant-fixture-one", self.state["created"][0]["Env"])

    def test_without_the_folder_the_launcher_environment_is_passed(self):
        tid = "t-20261201-002731-a003"
        self.task(tid)
        run_turn(self.m, tid, 1)
        env = self.state["created"][0]["Env"]
        for entry in ("CLAUDE_CODE_OAUTH_TOKEN=", "SANDBOX_AUTONOMOUS=1", "TZ=Europe/Rome"):
            self.assertIn(entry, env)
        self.assertFalse([e for e in env if e.startswith("SANDBOX_CLAUDE_MODEL=")])

    def test_no_graphics_card_unless_asked(self):
        tid = "t-20261201-002731-aaaa"
        self.task(tid)
        run_turn(self.m, tid, 1)
        self.assertNotIn("DeviceRequests", self.state["created"][0]["HostConfig"])

    def test_graphics_card_by_cdi_name_or_nvidia_runtime(self):
        self.m = Launcher(replace(self.m.config, gpu="nvidia.com/gpu=all"))
        tid = "t-20261201-002731-bbbb"
        self.task(tid)
        run_turn(self.m, tid, 1)
        body = self.state["created"][0]
        self.assertEqual(body["HostConfig"]["DeviceRequests"], [{"Driver": "cdi", "DeviceIDs": ["nvidia.com/gpu=all"]}])
        self.assertIn("NVIDIA_DRIVER_CAPABILITIES=all", body["Env"])
        self.assertEqual(gpu_request("nvidia"), [{"Driver": "nvidia", "Count": -1, "Capabilities": [["gpu"]]}])

    def test_a_sandboxed_runtime_when_asked(self):
        tid = "t-20261201-000009-eeee"
        self.task(tid)
        run_turn(self.m, tid, 1)
        self.assertNotIn("Runtime", self.state["created"][-1]["HostConfig"])
        self.m = Launcher(replace(self.m.config, runtime="runsc"))
        other = "t-20261201-000010-ffff"
        self.task(other)
        run_turn(self.m, other, 1)
        self.assertEqual(self.state["created"][-1]["HostConfig"]["Runtime"], "runsc")

    def test_too_many_tasks_at_once_are_refused(self):
        for i, tid in enumerate(("t-20261201-000001-aaaa", "t-20261201-000002-bbbb", "t-20261201-000003-cccc")):
            self.task(tid)
            if i < 2:
                run_turn(self.m, tid, 1)
            else:
                with self.assertRaises(RuntimeError) as e:
                    run_turn(self.m, tid, 1)
                self.assertIn("SANDBOX_MAX_WORKERS=2", str(e.exception))

    def test_at_the_limit_a_task_that_has_answered_makes_room(self):
        a, b, c = "t-20261201-000001-aaaa", "t-20261201-000002-bbbb", "t-20261201-000003-cccc"
        for tid in (a, b):
            self.task(tid)
            run_turn(self.m, tid, 1)
            self.m.running[tid] = WorkerState.RUNNING
        open(os.path.join(self.tasks, a, "turn-1.exit"), "w").write("0")  # a's agent has answered
        self.task(c)
        run_turn(self.m, c, 1)
        self.assertIsNone(inspect(self.m, a))
        self.assertIsNotNone(inspect(self.m, b))  # still working: left alone
        self.assertIsNotNone(inspect(self.m, c))

    def test_bad_requests_are_refused(self):
        with self.assertRaises(ValueError):
            run_turn(self.m, "../../etc", 1)
        with self.assertRaises(ValueError):
            run_turn(self.m, "t-20261201-000001-aaaa", 1)  # no such task: no prompt

    def test_a_renewed_login_reaches_the_sandbox_and_the_other_containers(self):
        a, b = "t-20261201-000001-aaaa", "t-20261201-000002-bbbb"
        for tid in (a, b):
            self.task(tid)
            run_turn(self.m, tid, 1)
        renewed = {"claudeAiOauth": {"expiresAt": 999, "refreshToken": "new"}}
        json.dump(renewed, open(os.path.join(self.workers, a, ".claude", ".credentials.json"), "w"))
        sync_logins(self.m)
        for home in (self.home, os.path.join(self.workers, b)):
            self.assertEqual(json.load(open(os.path.join(home, ".claude", ".credentials.json"))), renewed)


if __name__ == "__main__":
    unittest.main()


class SessionLauncherTest(LauncherTest):
    def test_a_session_gets_a_container_with_its_own_gateway_and_network(self):
        sid = "aa136373-d463-4ebf-b05a-0d1426fce718"
        answer = start_session(self.m, sid)
        self.assertEqual(answer["container"], "sbx-session-aa136373d463")
        self.assertEqual(answer["url"], "http://sbx-session-aa136373d463:8765")
        self.assertGreaterEqual(len(answer["key"]), 24)
        body = self.state["created"][-1]
        self.assertIn(f"PCCTL_GATEWAY_KEY=session:{answer['key']}", body["Env"])
        self.assertIn("SANDBOX_MCP_LISTEN=0.0.0.0:8765", body["Env"])
        mounts = body["HostConfig"]["Mounts"]
        self.assertEqual(
            [(m["Source"], m["Target"], m["VolumeOptions"]["Subpath"]) for m in mounts],
            [("sbx_workers", "/home/agent", "s-" + sid)],
        )  # no task folder, nothing else
        self.assertEqual(body["HostConfig"]["NetworkMode"], "sbx_s-aa136373d463")
        made = [b for p, b in self.state["networks"] if p == "/networks/create"]
        self.assertEqual(made[-1]["Name"], "sbx_s-aa136373d463")
        self.assertIn(("/networks/sbx_s-aa136373d463/connect", {"Container": "main-container"}), self.state["networks"])
        self.assertEqual(start_session(self.m, sid)["key"], answer["key"])  # the same container again
        self.assertEqual(len(self.state["created"]), 1)
        with self.assertRaises(ValueError):
            start_session(self.m, "../x")

    def test_tasks_and_sessions_are_capped_separately(self):
        self.m = Launcher(replace(self.m.config, max_sessions=1))
        start_session(self.m, "aa136373-d463-4ebf-b05a-0d1426fce718")
        tid = "t-20261201-000001-aaaa"
        self.task(tid)
        run_turn(self.m, tid, 1)  # a task still has room
        with self.assertRaises(RuntimeError) as e:
            start_session(self.m, "bb136373-d463-4ebf-b05a-0d1426fce718")
        self.assertIn("SANDBOX_MAX_SESSIONS=1", str(e.exception))


class SweepTest(LauncherTest):
    def test_a_worker_whose_container_vanished_is_recorded_as_removed(self):
        from sandboxd.launcher.service import forget_vanished
        from sandboxd.launcher.workers import load_state, save_state
        from sandboxd.records import TaskState

        old = time.time() - 3600
        gone, kept, fresh, done = "s-gone", "s-kept", "s-fresh", "s-done"
        for tid, start in ((gone, old), (kept, old), (fresh, time.time()), (done, old)):
            save_state(self.m, tid, TaskState.read({"task": tid, "starts": [start]}))
        save_state(self.m, done, load_state(self.m, done).stopped(old + 10))
        self.state["containers"]["sbx-session-kept"] = (kept, {"running": True})
        self.assertEqual(forget_vanished(self.m), [gone])
        self.assertIsNotNone(load_state(self.m, gone).removed)
        self.assertIsNone(load_state(self.m, kept).removed)
        self.assertIsNone(load_state(self.m, fresh).removed)  # it may be starting right now
        self.assertEqual(load_state(self.m, done).removed, old + 10)
        self.assertEqual(forget_vanished(self.m), [])

    def test_a_session_network_without_its_container_is_removed(self):
        sweep_networks(self.m)
        self.assertIn(
            ("/networks/sbx_s-cc136373d463/disconnect", {"Container": "main-container", "Force": True}),
            self.state["networks"],
        )


def contract_environment(root):
    task = "t-20261201-002731-fd9b"
    for folder in ("tasks", "workers", "home"):
        (root / folder).mkdir()
    (root / "tasks" / task).mkdir()
    (root / "tasks" / task / "turn-1.prompt").write_text("fixture prompt\n")
    (root / "token").write_text("fixture-launcher-token\n")
    return {
        "DOCKER_SOCKET": str(root / "fake.sock"),
        "SANDBOX_PROJECT": "fixture",
        "SANDBOX_IMAGE": "fixture:cpu",
        "SANDBOX_LAUNCHER_TASKS": str(root / "tasks"),
        "SANDBOX_LAUNCHER_WORKERS": str(root / "workers"),
        "SANDBOX_LAUNCHER_HOME": str(root / "home"),
        "SANDBOX_LAUNCHER_TOKEN_FILE": str(root / "token"),
        "SANDBOX_MAX_WORKERS": "2",
        "SANDBOX_WORKER_CPUS": "4",
        "SANDBOX_WORKER_MEMORY": "6g",
        "SANDBOX_WORKER_GPU": "nvidia.com/gpu=all",
        "SANDBOX_WORKER_RUNTIME": "runsc",
        "TZ": "UTC",
        "CLAUDE_CODE_OAUTH_TOKEN": "",
        "SANDBOX_AUTONOMOUS": "1",
        "SANDBOX_ACCOUNTS_DIR": str(root / "no-accounts"),
    }


def contract_snapshot(root, launcher, handler):
    import email.message
    import io
    import re

    task = "t-20261201-002731-fd9b"
    sid = "aa136373-d463-4ebf-b05a-0d1426fce718"

    def http(method, path, doc=None, key=True):
        h = object.__new__(handler)
        h.path = path
        h.command = method
        h.request_version = "HTTP/1.1"
        h.requestline = f"{method} {path} HTTP/1.1"
        h.client_address = ("192.0.2.1", 12345)
        h.close_connection = False
        h.headers = email.message.Message()
        if key:
            h.headers["Authorization"] = "Bearer fixture-launcher-token"
        payload = json.dumps(doc).encode() if doc is not None else b""
        h.headers["Content-Length"] = str(len(payload))
        h.rfile = io.BytesIO(payload)
        h.wfile = io.BytesIO()
        getattr(h, "do_" + method)()
        # BaseHTTPRequestHandler includes the interpreter's version in Server.
        return re.sub(r"Python/[^\r\n ]+", "Python/<version>", h.wfile.getvalue().decode())

    answers = {
        "health": http("GET", "/healthz", key=False),
        "turn": http("POST", "/turn", {"task": task, "turn": 1}),
        "task": http("GET", "/task/" + task),
        "session": http("POST", "/session", {"session": sid}),
        "session_reuse": http("POST", "/session", {"session": sid}),
        "workers": http("GET", "/workers"),
        "bad_task": http("GET", "/task/invalid"),
        "bad_turn": http("POST", "/turn", {"task": task, "turn": 0}),
        "not_found": http("GET", "/missing"),
        "unauthorized": http("GET", "/workers", key=False),
    }
    stop(launcher, task, "fixture")
    stop(launcher, "s-" + sid, "fixture")
    sweep_networks(launcher)
    state = {p.name: p.read_text() for p in sorted((root / "workers/.launcher").iterdir())}
    return {"requests": FakeDocker.state["requests"], "http": answers, "state": state}


class LauncherContractTest(unittest.TestCase):
    def test_complete_requests_and_http_match_original(self):
        from pathlib import Path
        from sandboxd.launcher.http import make_handler

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = contract_environment(root)
            FakeDocker.state = {"containers": {}, "created": [], "execs": [], "networks": []}
            with (
                patch.dict(os.environ, env, clear=True),
                patch("sandboxd.launcher.docker.UnixConnection", FakeConnection),
                patch("time.time", return_value=1796040000.0),
                patch("secrets.token_urlsafe", return_value="fixture-session-key-000000000000"),
                patch("os.chown"),
            ):
                launcher = Launcher(replace(Config.from_env(), start_timeout=5))
                result = contract_snapshot(root, launcher, make_handler(launcher))
            expected = json.loads((Path(ROOT) / "tests/golden/sandbox_launcher.json").read_text())
            # The Date header uses GMT; all variable timestamps and the session key are fixed.
            self.assertEqual(result, expected)


class DockerTransportTest(unittest.TestCase):
    def test_unix_connection_uses_configured_socket_and_timeout(self):
        import socket
        from sandboxd.launcher.docker import UnixConnection

        with patch("sandboxd.launcher.docker.socket.socket") as create:
            connection = UnixConnection("/fixture/docker.sock", timeout=8)
            connection.connect()
            create.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)
            create.return_value.settimeout.assert_called_once_with(8)
            create.return_value.connect.assert_called_once_with("/fixture/docker.sock")

    def test_attach_takes_over_the_connection_after_the_upgrade(self):
        from sandboxd.launcher.docker import DockerError, attach_exec, demultiplex

        with patch("sandboxd.launcher.docker.socket.socket") as create:
            connection = create.return_value
            connection.recv.side_effect = [
                b"HTTP/1.1 101 UPGRADED\r\nConnection: Upgrade\r\n",
                b"Upgrade: tcp\r\n\r\nfirst",
            ]
            stream, first = attach_exec("/fixture/docker.sock", "fixture-exec")
            self.assertIs(stream, connection)
            self.assertEqual(first, b"first")
            request = connection.sendall.call_args.args[0]
            self.assertTrue(request.startswith(b"POST /v1.45/exec/fixture-exec/start HTTP/1.1\r\n"))
            self.assertIn(b"Connection: Upgrade\r\nUpgrade: tcp\r\n", request)
            self.assertTrue(request.endswith(b'{"Detach": false, "Tty": true}'))
            connection.settimeout.assert_called_with(None)
            connection.recv.side_effect = [b"HTTP/1.1 404 Not Found\r\n\r\nno such exec"]
            with self.assertRaises(DockerError):
                attach_exec("/fixture/docker.sock", "missing")
            connection.close.assert_called_once()
        self.assertEqual(
            demultiplex(b"\x01\x00\x00\x00\x00\x00\x00\x03one\x02\x00\x00\x00\x00\x00\x00\x03two"), b"onetwo"
        )


class FakeStream:
    """The terminal of an attached exec: what the program writes comes from a queue, what is typed is kept."""

    def __init__(self, chunks=()):
        import queue

        self.chunks = queue.Queue()
        for chunk in chunks:
            self.chunks.put(chunk)
        self.sent = []
        self.closed = False

    def recv(self, size):
        return self.chunks.get(timeout=5)

    def sendall(self, data):
        self.sent.append(data)

    def shutdown(self, how):
        self.chunks.put(b"")

    def close(self):
        self.closed = True


def call(handler, method, path, doc=None, bearer=None):
    """Run one request through the launcher's handler without a socket; returns the status and the JSON body."""
    import email.message
    import io

    h = object.__new__(handler)
    h.path, h.command, h.request_version = path, method, "HTTP/1.1"
    h.requestline = f"{method} {path} HTTP/1.1"
    h.client_address = ("192.0.2.1", 12345)
    h.close_connection = False
    h.headers = email.message.Message()
    if bearer:
        h.headers["Authorization"] = f"Bearer {bearer}"
    payload = json.dumps(doc).encode() if doc is not None else b""
    h.headers["Content-Length"] = str(len(payload))
    h.rfile, h.wfile = io.BytesIO(payload), io.BytesIO()
    with patch("sys.stderr"):
        getattr(h, "do_" + method)()
    head, unused_separator, body = h.wfile.getvalue().partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


class AccountRoutesTest(LauncherFixture):
    def setUp(self):
        super().setUp()
        from sandboxd.launcher.http import make_handler

        for name, value in (("task-token", "fixture-task-token-0000"), ("control-token", "fixture-control-token-00")):
            open(os.path.join(self.tmp, name), "w").write(value + "\n")
        self.m.config = replace(
            self.m.config,
            token_file=os.path.join(self.tmp, "task-token"),
            control_token_file=os.path.join(self.tmp, "control-token"),
        )
        self.handler = make_handler(self.m)
        self.streams = []
        attached = patch(
            "sandboxd.launcher.account_logins.attach_exec", side_effect=lambda path, exec_id: (self.streams[-1], b"")
        )
        attached.start()
        self.addCleanup(attached.stop)
        quiet = patch("sys.stdout")
        quiet.start()
        self.addCleanup(quiet.stop)

    def wait_until_finished(self, login_id):
        from sandboxd.launcher.account_logins import login_view

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            view = login_view(self.m, login_id)
            if view["state"] != "running":
                return view
            time.sleep(0.01)
        self.fail(f"login {login_id} still running")

    def test_each_token_opens_only_its_own_routes(self):
        control, task = "fixture-control-token-00", "fixture-task-token-0000"
        self.assertEqual(call(self.handler, "GET", "/accounts/status", bearer=task)[0], 401)
        self.assertEqual(call(self.handler, "POST", "/accounts/login", {"agent": "codex"}, bearer=task)[0], 401)
        self.assertEqual(call(self.handler, "DELETE", "/accounts/login/0123456789abcdef", bearer=task)[0], 401)
        self.assertEqual(call(self.handler, "GET", "/workers", bearer=control)[0], 401)
        self.assertEqual(call(self.handler, "POST", "/session", {"session": "x"}, bearer=control)[0], 401)
        self.assertEqual(call(self.handler, "GET", "/workers", bearer=task)[0], 200)
        status, answer = call(self.handler, "GET", "/accounts/status", bearer=control)
        self.assertEqual((status, answer["lines"], answer["report"]), (200, ["curl: (7"], None))
        self.assertEqual(answer["deployment"]["folder"], "/srv/checkout/sandbox")
        create = [r for r in FakeDocker.state["requests"] if r[1] == "/v1.45/containers/main-container/exec"]
        self.assertEqual(json.loads(create[-1][2])["Cmd"], ["sandbox-run", "sandbox-accounts", "status", "--json"])
        self.assertEqual(call(self.handler, "GET", "/accounts/login/0123456789abcdef", bearer=control)[0], 404)
        self.assertEqual(call(self.handler, "POST", "/accounts/login", {"agent": "other"}, bearer=control)[0], 400)
        os.remove(os.path.join(self.tmp, "control-token"))
        self.assertEqual(call(self.handler, "GET", "/accounts/status", bearer=control)[0], 401)

    def wait_until_gone(self, *names):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            stopping = WorkerState.STOPPING in list(self.m.running.values())
            if not stopping and not set(names) & set(self.state["containers"]):
                return
            time.sleep(0.01)
        self.fail(f"{names} still there: {list(self.state['containers'])}")

    def test_a_stopped_session_loses_its_containers_and_gets_none_back(self):
        control, task = "fixture-control-token-00", "fixture-task-token-0000"
        sid, other = "aa136373-d463-4ebf-b05a-0d1426fce718", "bb136373-d463-4ebf-b05a-0d1426fce718"
        mine, theirs = "t-20261201-000001-aaaa", "t-20261201-000002-bbbb"
        for tid, owner in ((mine, sid), (theirs, other)):
            self.task(tid)
            turn = {"task": tid, "turn": 1, "session": owner}
            self.assertEqual(call(self.handler, "POST", "/turn", turn, bearer=task)[0], 200)
        self.assertEqual(call(self.handler, "POST", "/session", {"session": sid}, bearer=task)[0], 200)
        stop_it = ("POST", "/sessions/stop", {"session": sid})
        self.assertEqual(call(self.handler, *stop_it, bearer=task)[0], 401)
        self.assertEqual(
            call(self.handler, *stop_it, bearer=control), (200, {"session": sid, "stopping": ["s-" + sid, mine]})
        )
        self.wait_until_gone("sbx-session-aa136373d463", "sbx-task-" + mine[2:])
        self.assertEqual([t for t, unused in self.state["containers"].values()], [theirs])
        for path, doc in (("/session", {"session": sid}), ("/turn", {"task": mine, "turn": 1, "session": sid})):
            status, answer = call(self.handler, "POST", path, doc, bearer=task)
            self.assertEqual(status, 409)
            self.assertIn("was stopped from the admin", answer["error"])
        # the task itself goes on when another session asks for it
        again = {"task": mine, "turn": 1, "session": other}
        self.assertEqual(call(self.handler, "POST", "/turn", again, bearer=task)[0], 200)
        status, answer = call(self.handler, *stop_it, bearer=control)
        self.assertEqual((status, "no running container" in answer["error"]), (409, True))
        self.assertEqual(call(self.handler, "POST", "/sessions/stop", {"session": "../x"}, bearer=control)[0], 400)
        self.assertEqual(call(self.handler, "GET", "/sessions/stop", bearer=control)[0], 404)

    def test_status_takes_the_report_among_the_lines(self):
        from sandboxd.launcher.account_status import report_of

        report = {"agents": {}, "lines": ["Claude Code: no account"]}
        self.assertEqual(report_of(["warning: slow", json.dumps(report)]), report)
        self.assertIsNone(report_of(["Claude Code: no account", "{not json"]))

    def test_codex_device_login_gives_its_link_and_code(self):
        tick = "Logged in ✓\r\n".encode()
        self.streams.append(
            FakeStream(
                [
                    b"\x1b[1mFollow these steps\x1b[0m\r\n1. Open \x1b[94mhttps://auth.openai.com/codex/device\x1b[0m\r\n",
                    b"2. Enter this one-time code \x1b[94mABCD-12345\x1b[0m\r\n",
                    tick[:-3],
                    tick[-3:],
                    b"",
                ]
            )
        )
        control = "fixture-control-token-00"
        status, started = call(self.handler, "POST", "/accounts/login", {"agent": "codex"}, bearer=control)
        self.assertEqual(status, 200)
        view = self.wait_until_finished(started["id"])
        self.assertEqual((view["state"], view["exit"], view["agent"]), ("succeeded", 0, "codex"))
        self.assertEqual(view["url"], "https://auth.openai.com/codex/device")
        self.assertEqual(view["code"], "ABCD-12345")
        self.assertNotIn("\x1b", view["output"])
        self.assertNotIn("\r", view["output"])
        self.assertIn("Logged in ✓", view["output"])
        self.assertEqual(call(self.handler, "GET", f"/accounts/login/{started['id']}", bearer=control), (200, view))
        from sandboxd.launcher.account_logins import CODEX_LOGIN, FORGET_PID, RECORD_PID, pid_file

        bodies = [json.loads(r[2]) for r in FakeDocker.state["requests"] if r[1].endswith("/main-container/exec")]
        body = next(b for b in bodies if b.get("Tty"))
        pid = pid_file(started["id"])
        self.assertEqual(body["Cmd"], ["sh", "-c", RECORD_PID, pid, "sandbox-run", "sh", "-c", CODEX_LOGIN])
        self.assertTrue(body["Tty"] and body["AttachStdin"] and body["AttachStdout"])
        self.assertIn(["sh", "-c", FORGET_PID, pid], [b["Cmd"] for b in bodies])
        self.assertEqual(body["User"], "agent")
        self.assertTrue(self.streams[-1].closed)
        status, unused_body = call(self.handler, "DELETE", f"/accounts/login/{started['id']}", bearer=control)
        self.assertEqual((status, self.wait_until_finished(started["id"])["state"]), (200, "succeeded"))

    def test_claude_login_takes_the_pasted_code_and_can_be_cancelled(self):
        from sandboxd.launcher.account_logins import cancel_login, send_input, start_login

        link = "https://claude.ai/oauth/authorize?code=true&client_id=fixture&state=s1"
        prompt = f"Use the url below\r\n\x1b]8;;{link}\x07Sign in\x1b]8;;\x07\r\nPaste code here > "
        stream = FakeStream([prompt.encode()])
        self.streams.append(stream)
        login_id = start_login(self.m, "claude")["id"]
        with self.assertRaises(RuntimeError):
            start_login(self.m, "claude")
        deadline = time.monotonic() + 5
        while self.m.logins[login_id].url is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.m.logins[login_id].url, link)
        self.assertIsNone(self.m.logins[login_id].code)
        path = f"/accounts/login/{login_id}/input"
        answer = call(self.handler, "POST", path, {"text": "fixture-code#s1"}, bearer="fixture-control-token-00")
        self.assertEqual(answer, (200, {"ok": True}))
        self.assertEqual(stream.sent, [b"fixture-code#s1\r"])
        with self.assertRaises(ValueError):
            send_input(self.m, login_id, "two\nlines")
        body = json.loads([r for r in FakeDocker.state["requests"] if r[1].endswith("/exec")][-1][2])
        self.assertEqual(body["Env"], ["BROWSER=false"])
        self.assertEqual(body["Cmd"][4:], ["sandbox-run", "claude", "auth", "login", "--claudeai"])
        cancel_login(self.m, login_id)
        self.assertEqual(self.wait_until_finished(login_id)["state"], "cancelled")
        from sandboxd.launcher.account_logins import STOP_LOGIN, pid_file

        stops = [json.loads(r[2])["Cmd"] for r in FakeDocker.state["requests"] if r[1].endswith("/exec")]
        self.assertEqual(stops[-1], ["sh", "-c", STOP_LOGIN, pid_file(login_id)])
        self.assertTrue(stream.closed)
        with self.assertRaises(RuntimeError):
            send_input(self.m, login_id, "late")

    def test_a_login_left_running_is_cancelled_and_a_finished_one_forgotten(self):
        from sandboxd.launcher.account_logins import FORGET_AFTER_S, LOGIN_TIMEOUT_S, login_view, start_login
        from sandboxd.launcher.account_logins import sweep_logins

        stream = FakeStream()
        self.streams.append(stream)
        login_id = start_login(self.m, "codex")["id"]
        self.m.logins[login_id].started -= LOGIN_TIMEOUT_S + 1
        sweep_logins(self.m)
        self.assertEqual(self.wait_until_finished(login_id)["state"], "cancelled")
        self.assertTrue(stream.closed)
        self.m.logins[login_id].finished -= FORGET_AFTER_S + 1
        with self.assertRaises(LookupError):
            login_view(self.m, login_id)

    def test_logout_runs_the_agents_own_logout_and_removes_every_copy(self):
        control, task = "fixture-control-token-00", "fixture-task-token-0000"
        stored = [os.path.join(self.home, ".claude", ".credentials.json")]
        for worker in ("t-20261202-151937-8196", "s-cc136373-d463-4ebf-b05a-0d1426fce718"):
            os.makedirs(os.path.join(self.workers, worker, ".claude"))
            stored.append(os.path.join(self.workers, worker, ".claude", ".credentials.json"))
            json.dump({"claudeAiOauth": {"expiresAt": 200}}, open(stored[-1], "w"))
        self.m.running["t-20261202-151937-8196"] = WorkerState.RUNNING
        self.assertEqual(call(self.handler, "POST", "/accounts/logout", {"agent": "claude"}, bearer=task)[0], 401)
        self.assertEqual(call(self.handler, "POST", "/accounts/logout", {"agent": "opencode"}, bearer=control)[0], 400)
        self.assertTrue(all(os.path.exists(path) for path in stored))
        answer = call(self.handler, "POST", "/accounts/logout", {"agent": "claude"}, bearer=control)
        self.assertEqual(answer, (200, {"ok": True}))
        bodies = [json.loads(r[2]) for r in FakeDocker.state["requests"] if r[1].endswith("/main-container/exec")]
        self.assertEqual(bodies[-1]["Cmd"], ["sandbox-run", "claude", "auth", "logout"])
        self.assertEqual(bodies[-1]["User"], "agent")
        self.assertFalse([path for path in stored if os.path.exists(path)])
        self.assertTrue(os.path.exists(os.path.join(self.home, ".codex", "auth.json")))
        sync_logins(self.m)
        self.assertFalse([path for path in stored if os.path.exists(path)])
        self.assertEqual(call(self.handler, "POST", "/accounts/logout", {"agent": "claude"}, bearer=control)[0], 200)

    def test_limits_route_runs_the_refresh_in_the_sandbox_container_and_returns_its_report(self):
        from sandboxd.launcher.sandbox_exec import SandboxOutput

        control, task = "fixture-control-token-00", "fixture-task-token-0000"
        self.assertEqual(call(self.handler, "POST", "/accounts/limits", bearer=task)[0], 401)
        status, answer = call(self.handler, "POST", "/accounts/limits", bearer=control)
        self.assertEqual(status, 409)
        self.assertEqual(answer["error"], "sandbox-limits refresh gave no report in the sandbox container")
        create = [r for r in FakeDocker.state["requests"] if r[1] == "/v1.45/containers/main-container/exec"]
        self.assertEqual(json.loads(create[-1][2])["Cmd"], ["sandbox-run", "sandbox-limits", "refresh"])
        agents = {"claude": {"windows": {"five_hour": {"used_pct": 40.0}}, "error": None}}
        printed = SandboxOutput("x1", "sandbox-run: warning\r\n" + json.dumps({"agents": agents}) + "\r\n")
        with patch("sandboxd.launcher.account_limits.run_in_sandbox", return_value=printed):
            answer = call(self.handler, "POST", "/accounts/limits", bearer=control)
        self.assertEqual(answer, (200, {"agents": agents}))

    def test_logout_removes_the_login_of_a_stopped_sandbox_and_waits_for_a_running_login(self):
        from sandboxd.launcher.account_logins import cancel_login, start_login
        from sandboxd.launcher.account_logout import log_out

        stored = os.path.join(self.home, ".codex", "auth.json")
        self.streams.append(FakeStream())
        login_id = start_login(self.m, "codex")["id"]
        with self.assertRaisesRegex(RuntimeError, "a login of codex is running"):
            log_out(self.m, "codex")
        self.assertTrue(os.path.exists(stored))
        cancel_login(self.m, login_id)
        stopped = RuntimeError("the sandbox service of sbx is not running")
        with patch("sandboxd.launcher.sandbox_exec.sandbox_container", side_effect=stopped):
            self.assertEqual(log_out(self.m, "codex"), {"ok": True})
        self.assertFalse(os.path.exists(stored))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".claude", ".credentials.json")))

    def test_codex_login_replaces_the_stored_login_only_when_it_succeeds(self):
        import subprocess
        import tempfile

        from sandboxd.launcher.account_logins import CODEX_LOGIN

        with tempfile.TemporaryDirectory() as home:
            bin_dir, stored = os.path.join(home, "bin"), os.path.join(home, ".codex", "auth.json")
            os.makedirs(bin_dir)
            os.makedirs(os.path.dirname(stored))
            open(stored, "w").write("old")
            fake = os.path.join(bin_dir, "codex")
            open(fake, "w").write(
                '#!/bin/sh\n[ -f "$CODEX_HOME/auth.json" ] && exit 9\n'
                'echo "$CODEX_HOME" > "$HOME/seen"\n[ "$RESULT" = ok ] || exit 1\n'
                'echo new > "$CODEX_HOME/auth.json"\n'
            )
            os.chmod(fake, 0o755)
            env = {"HOME": home, "PATH": bin_dir + ":/usr/bin:/bin", "TMPDIR": home}
            failed = subprocess.run(["sh", "-c", CODEX_LOGIN], env={**env, "RESULT": "no"}, check=False)
            self.assertEqual((failed.returncode, open(stored).read()), (1, "old"))
            done = subprocess.run(["sh", "-c", CODEX_LOGIN], env={**env, "RESULT": "ok"}, check=False)
            self.assertEqual((done.returncode, open(stored).read().strip()), (0, "new"))
            self.assertEqual(os.stat(stored).st_mode & 0o777, 0o600)
            self.assertFalse(os.path.exists(open(os.path.join(home, "seen")).read().strip()))

    def test_terminal_text_parsing(self):
        from sandboxd.launcher.login_output import device_code, first_url, plain_text

        raw = "\x1b[2J\x1b[H\x1b(B\x1b[?25lOpen \x1b[4mhttps://example.org/a?b=1).\x1b[24m\r\nCode: WXYZ-98765\x07\r\n"
        text = plain_text(raw)
        self.assertEqual(text, "Open https://example.org/a?b=1).\nCode: WXYZ-98765\n")
        self.assertEqual(first_url(text), "https://example.org/a?b=1")
        self.assertEqual(device_code(text), "WXYZ-98765")
        self.assertIsNone(device_code("https://EXAMPLE-ABCD.org/ABCD-EFGH no code"))
        self.assertIsNone(first_url("http://insecure.example"))
