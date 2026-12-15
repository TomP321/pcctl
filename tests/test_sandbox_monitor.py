"""The monitor preserves records from changed sources and supports audited administrative deletion."""

import json
import time
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "sandbox/image/lib"))
from sandboxd.monitor import Config, Monitor
from sandboxd.monitor.agent_usage import AgentUsage, poll_agents
from sandboxd.monitor.context import event
from sandboxd.monitor.limits import limits_summary, limits_text
from sandboxd.monitor.machines import Workers, poll_workers
from sandboxd.monitor.sessions import Sessions, poll_sessions
from sandboxd.monitor.tails import Tail, poll_tail
from sandboxd.monitor.tokens import agent_summary
from sandboxd.monitor.usage import usage_summary, usage_text
from sandboxd.monitor.videos import Videos, poll_videos


def load(src, store):
    return Monitor(
        Config.from_env(
            {**os.environ, "SANDBOX_MONITOR_SOURCE": src, "SANDBOX_MONITOR_STORE": store, "PCCTL_ROOT": ROOT}
        )
    )


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src, self.store = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "store")
        os.makedirs(os.path.join(self.src, "Videos", "pcctl", "watch"))
        os.makedirs(self.store)
        self.m = load(self.src, self.store)
        self.log = os.path.join(self.src, "activity.jsonl")

    def copied(self, name="journal"):
        folder = os.path.join(self.store, name)
        return "".join(open(os.path.join(folder, n)).read() for n in sorted(os.listdir(folder)) if n.endswith(".jsonl"))

    def events(self):
        try:
            return [json.loads(x)["event"] for x in open(os.path.join(self.store, "events.jsonl"))]
        except OSError:
            return []

    def test_partial_line_survives_restart(self) -> None:
        from pathlib import Path

        path = Path(self.log)
        path.write_bytes(b'{"n": 1}\n{"n":')
        tail = Tail(self.m, "journal", path)
        poll_tail(tail)
        poll_tail(tail)
        tail.f.close()
        self.assertEqual(self.copied(), '{"n": 1}\n')
        with path.open("ab") as stream:
            stream.write(b" 2}\n")
        resumed = Tail(self.m, "journal", path)
        self.addCleanup(resumed.f.close)
        poll_tail(resumed)
        self.assertEqual(self.copied(), '{"n": 1}\n{"n": 2}\n')

    def test_lines_survive_rotation_truncation_and_removal(self):
        t = Tail(self.m, "journal", self.log)
        with open(self.log, "w") as f:
            f.write('{"n": 1}\n{"n": 2}\n{"n": 3')  # the third line is not finished yet
        poll_tail(t)
        poll_tail(t)
        self.assertEqual(self.copied(), '{"n": 1}\n{"n": 2}\n')
        with open(self.log, "a") as f:
            f.write("}\n")
        poll_tail(t)
        self.assertEqual(self.copied().count("\n"), 3)
        os.replace(self.log, self.log + ".1")  # rotation: a new file takes the name
        with open(self.log, "w") as f:
            f.write('{"n": 4}\n')
        poll_tail(t)
        poll_tail(t)
        self.assertIn('{"n": 4}', self.copied())
        self.assertEqual(self.events(), [])
        with open(self.log, "w") as f:  # rewritten shorter: history "cleaned up"
            f.write("{}\n")
        poll_tail(t)
        poll_tail(t)
        self.assertIn("source_truncated", self.events())
        os.unlink(self.log)
        os.unlink(self.log + ".1")  # and then deleted outright
        poll_tail(t)
        self.assertIn("source_removed", self.events())
        for n in (1, 2, 3, 4):  # everything that was ever written is still here
            self.assertIn(f'{{"n": {n}}}', self.copied())

    def test_restart_does_not_copy_twice(self):
        with open(self.log, "w") as f:
            f.write('{"n": 1}\n')
        t = Tail(self.m, "journal", self.log)
        poll_tail(t)
        poll_tail(t)
        t2 = Tail(self.m, "journal", self.log)  # the monitor container restarted
        with open(self.log, "a") as f:
            f.write('{"n": 2}\n')
        poll_tail(t2)
        poll_tail(t2)
        self.assertEqual(self.copied(), '{"n": 1}\n{"n": 2}\n')

    def test_videos_are_kept_when_the_original_goes(self):
        v = Videos(self.m)
        seg = os.path.join(self.src, "Videos", "pcctl", "watch", "watch-1.mp4")
        with open(seg, "wb") as f:
            f.write(b"x" * 1000)
        poll_videos(v)
        kept = os.path.join(self.store, "videos", "watch", "watch-1.mp4")
        self.assertEqual(os.path.getsize(kept), 1000)
        self.assertTrue(v.alive)
        os.unlink(seg)
        poll_videos(v)
        self.assertEqual(os.path.getsize(kept), 1000)
        self.assertIn("video_removed_while_recording", self.events())
        self.assertIn("screen_recording_silent", self.events())


if __name__ == "__main__":
    unittest.main()


class UsageTest(unittest.TestCase):
    """Token use of the agents and the sandbox's resource samples, as the monitor reports them."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src, self.store = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "store")
        os.makedirs(self.store)
        prices = os.path.join(self.tmp, "prices.json")
        with open(prices, "w") as f:
            json.dump(
                {
                    "claude-opus-5-5": {
                        "input": 4,
                        "output": 20,
                        "cache_read": 0.2,
                        "cache_write_5m": 5,
                        "cache_write_1h": 8,
                    }
                },
                f,
            )
        os.environ["SANDBOX_PRICES"] = prices
        self.addCleanup(os.environ.pop, "SANDBOX_PRICES", None)
        self.m = load(self.src, self.store)

    def write(self, rel, lines, mode="a"):
        path = os.path.join(self.src, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))

    def test_claude_requests_counted_once_and_priced(self):
        usage = {
            "input_tokens": 1000,
            "cache_read_input_tokens": 50000,
            "cache_creation_input_tokens": 3000,
            "cache_creation": {"ephemeral_1h_input_tokens": 2000},
            "output_tokens": 500,
        }
        msg = lambda mid, kind: {
            "type": "assistant",
            "sessionId": "s1",
            "timestamp": "2026-11-30T13:00:00.000Z",
            "message": {"id": mid, "model": "claude-opus-5-5", "usage": usage, "content": [{"type": kind}]},
        }
        rel = ".claude/projects/-home-agent-work/s1.jsonl"
        self.write(rel, [{"type": "user", "message": {"content": "hi"}}, msg("m1", "thinking"), msg("m1", "text")])
        a = AgentUsage(self.m)
        poll_agents(a)
        self.write(rel, [msg("m1", "tool_use"), msg("m2", "text")])  # m1 again (one line per block), then m2
        poll_agents(a)
        rows, _ = agent_summary(self.m, None, None)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(
            (r["agent"], r["requests"], r["input"], r["cache_read"], r["cache_write"], r["output"]),
            ("claude", 2, 2000, 100000, 6000, 1000),
        )
        one = (1000 * 4 + 500 * 20 + 50000 * 0.2 + 1000 * 5 + 2000 * 8) / 1e6
        self.assertAlmostEqual(r["cost_usd"], round(2 * one, 4))
        a2 = AgentUsage(self.m)  # restart: nothing counted twice
        poll_agents(a2)
        self.assertEqual(agent_summary(self.m, None, None)[0][0]["requests"], 2)

    def test_opencode_requests_come_from_the_usage_plugin_lines(self):
        step = lambda inp, read: {
            "t": 1796000000.5,
            "session": "ses_1",
            "message": "m",
            "model": "fixture-model",
            "provider": "sandbox",
            "tokens": {"input": inp, "output": 40, "reasoning": 7, "cache": {"read": read, "write": 0}},
            "cost": 0,
        }
        self.write(".local/share/opencode/usage/ses_1.jsonl", [step(1000, 0), {"tokens": "damaged"}, step(50, 1000)])
        options = {"options": {"reasoningEffort": "low"}}
        document = {"providers": {"sandbox": {"models": {"fixture-model": options}}}}
        self.write(".config/opencode/opencode.json", [document], mode="w")
        poll_agents(AgentUsage(self.m))
        r = agent_summary(self.m, None, None)[0][0]
        self.assertEqual(
            (r["agent"], r["session"], r["model"], r["requests"], r["input"], r["cache_read"], r["output"]),
            ("opencode", "ses_1", "fixture-model", 2, 1050, 1000, 80),
        )
        self.assertIsNone(r["cost_usd"])
        self.assertEqual(agent_summary(self.m, None, None, by="run")[0][0]["effort"], "low")

    def test_codex_counts_differences_of_totals_and_keeps_plan_limits(self):
        tc = lambda total, inp, cached, out: {
            "type": "event_msg",
            "timestamp": "2026-11-30T13:05:00Z",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": inp,
                        "cached_input_tokens": cached,
                        "output_tokens": out,
                        "total_tokens": total,
                    }
                },
                "rate_limits": {"primary": {"used_percent": 12.0, "window_minutes": 300}},
            },
        }
        self.write(
            ".codex/sessions/2026/11/30/rollout-x.jsonl",
            [
                {"type": "session_meta", "payload": {"id": "c1"}},
                {"type": "turn_context", "payload": {"model": "gpt-test", "effort": "high"}},
                tc(1100, 1000, 800, 100),
                tc(1100, 1000, 800, 100),
                tc(3300, 3000, 2500, 300),
            ],
        )
        poll_agents(AgentUsage(self.m))
        rows, limits = agent_summary(self.m, None, None)
        r = rows[0]
        self.assertEqual(
            (r["agent"], r["session"], r["model"], r["requests"], r["input"], r["cache_read"], r["output"]),
            ("codex", "c1", "gpt-test", 2, 500, 2500, 300),
        )
        self.assertIsNone(r["cost_usd"])  # no price for that model
        self.assertEqual(limits["codex"]["primary"]["used_pct"], 12.0)
        self.assertEqual(agent_summary(self.m, None, None, by="run")[0][0]["effort"], "high")

    def test_claude_effort_prefers_request_over_settings(self):
        from pathlib import Path
        from sandboxd.monitor.agent_usage import claude_line

        settings = Path(self.src) / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"effortLevel":"high"}')
        state = AgentUsage(self.m)
        msg = {"type": "assistant", "message": {"model": "claude-test", "usage": {}}}
        self.assertEqual(claude_line(state, msg, {}, "test").effort, "high")
        msg["message"]["effort"] = "low"
        self.assertEqual(claude_line(state, msg, {}, "test").effort, "low")
        settings.unlink()
        del msg["message"]["effort"]
        self.assertIsNone(claude_line(state, msg, {}, "test").effort)

    def test_usage_summary_of_samples(self):
        t0 = 1796040000.0
        samples = [
            {
                "t": t0 + 5 * i,
                "dt": 5,
                "cpus": 4,
                "cpu_pct": 25.0 * (i % 2),
                "cpu_cores": 1.0 * (i % 2),
                "mem": 10**9 * (1 + i),
                "mem_limit": 8 * 10**9,
                "io_r": 1000,
                "io_w": 2000,
                "net_rx": 500,
                "net_tx": 100,
                "pids": 30 + i,
                "top": [{"pid": 7, "name": "blender", "cpu": 100.0, "rss": 2 * 10**9}],
            }
            for i in range(4)
        ]
        samples[-1]["home"], samples[-1]["home_free"] = 3 * 10**9, 10**11
        os.makedirs(os.path.join(self.store, "usage"))
        with open(os.path.join(self.store, "usage", "usage-20261130.jsonl"), "w") as f:
            f.write("".join(json.dumps(s) + "\n" for s in samples))
        u = usage_summary(self.m, None, None, step=10)
        self.assertEqual(u["samples"], 4)
        self.assertEqual(u["cpu_pct"], {"avg": 12.5, "max": 25.0})
        self.assertEqual(u["mem"]["max"], 4 * 10**9)
        self.assertEqual((u["io"]["read"], u["net"]["sent"], u["pids_max"]), (4000, 400, 33))
        self.assertEqual(u["programs"][0]["name"], "blender")
        self.assertEqual(u["programs"][0]["cpu_s"], 20.0)
        self.assertEqual(u["home"]["bytes"], 3 * 10**9)
        self.assertGreaterEqual(len(u["series"]), 2)
        text = usage_text(self.m, u, None, None)
        self.assertIn("CPU        avg 12.5%", text)
        self.assertIn("blender", text)


class SessionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src, self.store = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "store")
        os.makedirs(self.store)
        os.environ["SANDBOX_MONITOR_SESSIONS"] = os.path.join(self.tmp, "sessions")
        self.addCleanup(os.environ.pop, "SANDBOX_MONITOR_SESSIONS", None)
        self.m = load(self.src, self.store)

    def test_session_folder_copied_and_completed_with_its_own_journal(self):
        sid = "1b4e28ba-2fa1-41d2-883f-0016d3cca427"
        t = 1796040000.0
        d = os.path.join(self.src, ".local/state/pcctl/sessions", sid)
        os.makedirs(os.path.join(d, "screenshot"))
        os.makedirs(os.path.join(d, "messages"))
        os.makedirs(os.path.join(d, "input"))  # empty: must still be there in the copy
        json.dump(
            {"id": sid, "started": t, "last": t + 30, "client": {"name": "claude-code"}, "calls": 2, "started_at": "x"},
            open(os.path.join(d, "session.json"), "w"),
        )
        open(os.path.join(d, "messages", "transcript.md"), "w").write("# Session\n")
        open(os.path.join(d, "screenshot", "0001-screenshot.png"), "wb").write(b"\x89PNG")
        os.makedirs(os.path.join(self.store, "journal"))
        with open(os.path.join(self.store, "journal", "journal-20261130.jsonl"), "w") as f:
            for key, op in ((f"claude:remote-{sid[:8]}", "click"), ("codex:remote-00000000", "type")):
                f.write(json.dumps({"t": t + 10, "key": key, "agent": key.split(":")[0], "op": op, "d": {}}) + "\n")
        poll_sessions(Sessions(self.m))
        out = os.path.join(self.tmp, "sessions", sid)
        self.assertEqual(open(os.path.join(out, "messages", "transcript.md")).read(), "# Session\n")
        self.assertTrue(os.path.exists(os.path.join(out, "screenshot", "0001-screenshot.png")))
        self.assertTrue(os.path.isdir(os.path.join(out, "input")))
        log = open(os.path.join(out, "log", "journal.log")).read()
        self.assertIn("click", log)
        self.assertNotIn("type", log)  # another session's entry is not in this one
        self.assertTrue(os.path.exists(os.path.join(out, "log", "usage.txt")))
        self.assertEqual(json.load(open(os.path.join(out, "monitor.json")))["video"], "none")  # no recording here
        os.unlink(os.path.join(d, "messages", "transcript.md"))  # removed in the sandbox: the copy stays
        poll_sessions(Sessions(self.m))
        self.assertTrue(os.path.exists(os.path.join(out, "messages", "transcript.md")))

    def test_json_usage_of_two_tasks_and_old_records(self):
        from pathlib import Path
        from dataclasses import replace
        from sandboxd.monitor.session_usage import session_usage, list_usage
        from sandboxd.monitor.models import AgentKind, TokenRecord

        sid = "1b4e28ba-2fa1-41d2-883f-0016d3cca427"
        t = 1796040000.0
        workers = Path(self.tmp) / "workers"
        self.m.config = replace(self.m.config, workers_src=str(workers))
        folder = Path(self.src) / ".local/state/pcctl/sessions" / sid
        (folder / "log").mkdir(parents=True)
        (folder / "session.json").write_text(
            json.dumps({"id": sid, "started": t, "last": t + 30, "tools": {"task": 2}})
        )
        tids = ["t-20261130-120000-aaaa", "t-20261130-120000-bbbb"]
        (folder / "log/transcript.jsonl").write_text(
            "".join(json.dumps({"tool": "task", "result": tid}) + "\n" for tid in tids)
        )
        (workers / ".launcher").mkdir(parents=True)
        for tid, agent, effort in zip(tids, (AgentKind.CLAUDE, AgentKind.CODEX), (None, "high")):
            (workers / ".launcher" / (tid + ".json")).write_text(json.dumps({"starts": [t], "removed": t + 60}))
            records = Path(self.m.config.workers_store) / tid / "agents"
            records.mkdir(parents=True)
            record = TokenRecord(
                t + 10, agent, "fixture", "unknown-model", 100, 20, 3, 4, 5, "fixture", effort=effort
            ).document()
            if effort is None:
                self.assertIsNone(record.pop("effort"))
                self.assertIsNone(TokenRecord(**record).effort)
            (records / "agents-20261130.jsonl").write_text(json.dumps(record) + "\n")
        poll_sessions(Sessions(self.m))
        dest = Path(self.m.config.sessions) / sid
        usage = session_usage(self.m, dest)
        self.assertEqual(usage, json.loads((dest / "log/usage.json").read_text()))
        # the containers stay up until t + 60, but the work ended with the last call
        self.assertEqual(usage["duration_s"], 30)
        self.assertEqual([r["duration_s"] for r in usage["runs"]], [10, 10])
        self.assertEqual(usage["calls"], {"task": 2})
        self.assertEqual(
            [(r["task"], r["harness"], r["effort"]) for r in usage["runs"]],
            [(tids[0], "claude-code", None), (tids[1], "codex", "high")],
        )
        self.assertEqual(usage["total"]["tokens"], {"input": 200, "cache_read": 40, "cache_write": 14, "output": 10})
        self.assertEqual(usage["total"]["requests"], 2)
        self.assertIsNone(usage["total"]["cost_usd"])
        self.assertEqual(list_usage(dest)["runs"][1]["effort"], "high")

    def test_tokens_of_the_next_session_are_not_counted(self):
        sid = "3b4e28ba-2fa1-41d2-883f-0016d3cca427"
        t = 1796040000.0
        d = os.path.join(self.src, ".local/state/pcctl/sessions", sid)
        os.makedirs(d)
        json.dump({"id": sid, "started": t, "last": t + 30, "calls": 1}, open(os.path.join(d, "session.json"), "w"))
        os.makedirs(os.path.join(self.store, "agents"))
        with open(os.path.join(self.store, "agents", "agents-20261130.jsonl"), "w") as f:
            f.write(
                json.dumps({"t": t + 10, "agent": "codex", "model": "gpt-6.2-sol", "input": 100, "output": 5}) + "\n"
            )
            f.write(
                json.dumps({"t": t + 33, "agent": "claude", "model": "claude-opus-5-5", "input": 7, "output": 1}) + "\n"
            )
        poll_sessions(Sessions(self.m))
        text = open(os.path.join(self.tmp, "sessions", sid, "log", "usage.txt")).read()
        self.assertIn("gpt-6.2-sol", text)
        self.assertNotIn("claude-opus-5-5", text)  # 3 s after the session's last call: another session

    def test_session_with_a_call_in_progress_is_not_completed(self):
        sid = "2b4e28ba-2fa1-41d2-883f-0016d3cca427"
        t = time.time() - 600  # quiet for 10 minutes, but a task is running
        d = os.path.join(self.src, ".local/state/pcctl/sessions", sid)
        os.makedirs(d)
        meta = {"id": sid, "started": t, "last": t, "busy": 1, "busy_since": t, "calls": 0}
        json.dump(meta, open(os.path.join(d, "session.json"), "w"))
        poll_sessions(Sessions(self.m))
        out = os.path.join(self.tmp, "sessions", sid)
        self.assertFalse(os.path.exists(os.path.join(out, "monitor.json")))
        meta.update(busy=0, busy_since=None, last=t + 300, calls=1)  # the task answered
        json.dump(meta, open(os.path.join(d, "session.json"), "w"))
        poll_sessions(Sessions(self.m))
        self.assertEqual(json.load(open(os.path.join(out, "monitor.json")))["for_last"], t + 300)


class TaskContainersTest(unittest.TestCase):
    """A task runs in a container of its own: the session waits for it and gets its records, not another's."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src, self.store = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "store")
        self.workers = os.path.join(self.tmp, "workers")
        os.makedirs(self.store)
        os.environ["SANDBOX_MONITOR_SESSIONS"] = os.path.join(self.tmp, "sessions")
        os.environ["SANDBOX_MONITOR_WORKERS"] = self.workers
        self.addCleanup(os.environ.pop, "SANDBOX_MONITOR_SESSIONS", None)
        self.addCleanup(os.environ.pop, "SANDBOX_MONITOR_WORKERS", None)
        self.m = load(self.src, self.store)

    def worker(self, tid, t, model, removed=None):
        home = os.path.join(self.workers, tid)
        os.makedirs(os.path.join(home, ".local/state/pcctl"))
        os.makedirs(os.path.join(home, ".local/state/sandbox"))
        os.makedirs(os.path.join(home, ".claude/projects/x"), exist_ok=True)
        with open(os.path.join(home, ".local/state/pcctl/activity.jsonl"), "w") as f:
            f.write(
                json.dumps(
                    {"t": t + 5, "key": "claude:abc", "agent": "claude", "op": "shell", "d": {"cmd": f"blender {tid}"}}
                )
                + "\n"
            )
        with open(os.path.join(home, ".local/state/sandbox/exec.jsonl"), "w") as f:
            f.write(json.dumps({"t": t + 6, "pid": 7, "ppid": 1, "cwd": "/", "cmd": f"ffmpeg-{tid}"}) + "\n")
        with open(os.path.join(home, ".claude/projects/x/s.jsonl"), "w") as f:
            from datetime import datetime, timezone

            iso = datetime.fromtimestamp(t + 10, timezone.utc).isoformat()
            f.write(
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": iso,
                        "sessionId": "s",
                        "message": {"id": "m1", "model": model, "usage": {"input_tokens": 3, "output_tokens": 2}},
                    }
                )
                + "\n"
            )
        os.makedirs(os.path.join(home, "Videos/pcctl/terminal"))
        with open(os.path.join(home, "Videos/pcctl/terminal", f"{tid}-turn1.cast"), "w") as f:
            f.write(
                json.dumps({"version": 2, "width": 120, "height": 40})
                + "\n"
                + json.dumps([0.5, "o", f"\x1b[1mworking on {tid}\x1b[0m\r\n"])
                + "\n"
            )
        os.makedirs(os.path.join(self.workers, ".launcher"), exist_ok=True)
        st = {"task": tid, "starts": [t], "container": f"sandbox-task-{tid[2:]}"}
        if removed:
            st["removed"] = removed
        json.dump(st, open(os.path.join(self.workers, ".launcher", tid + ".json"), "w"))

    def test_session_waits_for_its_container_and_gets_its_records_only(self):
        t = float(int(time.time()) - 900)
        mine, other = "t-20261130-100000-aaaa", "t-20261130-100001-bbbb"
        self.worker(mine, t, "claude-opus-5-5")
        self.worker(other, t, "gpt-6.2-sol", removed=t + 100)
        sid = "4b4e28ba-2fa1-41d2-883f-0016d3cca427"
        d = os.path.join(self.src, ".local/state/pcctl/sessions", sid)
        os.makedirs(os.path.join(d, "log"))
        json.dump(
            {"id": sid, "started": t, "last": t + 30, "calls": 1, "tools": {"task": 1}},
            open(os.path.join(d, "session.json"), "w"),
        )
        with open(os.path.join(d, "log", "transcript.jsonl"), "w") as f:
            f.write(
                json.dumps(
                    {
                        "n": 1,
                        "tool": "task",
                        "args": {"action": "start"},
                        "result": [{"type": "text", "text": f"Task {mine} · claude · answer"}],
                    }
                )
                + "\n"
            )
        w = Workers(self.m)
        for n in range(1, 12):
            poll_workers(w, n)
        poll_sessions(Sessions(self.m))
        out = os.path.join(self.tmp, "sessions", sid)
        self.assertFalse(os.path.exists(os.path.join(out, "monitor.json")))  # its container still exists
        st = json.load(open(os.path.join(self.workers, ".launcher", mine + ".json")))
        st["removed"] = t + 200
        json.dump(st, open(os.path.join(self.workers, ".launcher", mine + ".json"), "w"))
        poll_sessions(Sessions(self.m))
        done = json.load(open(os.path.join(out, "monitor.json")))
        self.assertEqual(done["tasks"], [mine])
        self.assertEqual(done["for_last"], t + 200)
        journal_log = open(os.path.join(out, "log", "journal.log")).read()
        exec_log = open(os.path.join(out, "log", "exec.log")).read()
        usage = open(os.path.join(out, "log", "usage.txt")).read()
        self.assertIn(f"blender {mine}", journal_log)
        self.assertNotIn(other, journal_log)
        self.assertIn(f"ffmpeg-{mine}", exec_log)
        self.assertNotIn(f"ffmpeg-{other}", exec_log)
        self.assertIn("claude-opus-5-5", usage)
        self.assertNotIn("gpt-6.2-sol", usage)  # the task running beside it in another container
        self.assertNotIn("own container (gateway", usage)  # no desktop tools: no section for the sandbox
        term = os.path.join(out, "terminal")  # the task's terminal recording, three ways
        self.assertEqual(sorted(os.listdir(term)), [f"{mine}-turn1.cast", f"{mine}.html", f"{mine}.txt"])
        self.assertEqual(open(os.path.join(term, f"{mine}.txt")).read(), f"working on {mine}\n")
        self.assertIn("AsciinemaPlayer.create", open(os.path.join(term, f"{mine}.html")).read())

    def test_a_session_with_its_own_container_takes_its_records_from_there(self):
        t = float(int(time.time()) - 900)
        sid = "5b4e28ba-2fa1-41d2-883f-0016d3cca427"
        self.worker("s-" + sid, t, "claude-opus-5-5")
        d = os.path.join(self.src, ".local/state/pcctl/sessions", sid)
        os.makedirs(os.path.join(d, "log"))
        json.dump(
            {"id": sid, "started": t, "last": t + 30, "calls": 2, "tools": {"shell": 2}},
            open(os.path.join(d, "session.json"), "w"),
        )
        os.makedirs(os.path.join(self.store, "journal"))
        with open(
            os.path.join(self.store, "journal", time.strftime("journal-%Y%m%d.jsonl", time.localtime(t))), "w"
        ) as f:
            f.write(
                json.dumps(
                    {
                        "t": t + 6,
                        "key": f"other:remote-{sid[:8]}",
                        "agent": "other",
                        "op": "shell",
                        "d": {"cmd": "on-the-sandbox"},
                    }
                )
                + "\n"
            )
        w = Workers(self.m)
        for n in range(1, 12):
            poll_workers(w, n)
        poll_sessions(Sessions(self.m))
        out = os.path.join(self.tmp, "sessions", sid)
        journal_log = open(os.path.join(out, "log", "journal.log")).read()
        self.assertIn(f"blender s-{sid}", journal_log)  # what happened in the session's container
        self.assertNotIn("on-the-sandbox", journal_log)
        self.assertIn(f"ffmpeg-s-{sid}", open(os.path.join(out, "log", "exec.log")).read())
        usage = open(os.path.join(out, "log", "usage.txt")).read()
        self.assertIn("session's own container", usage)
        self.assertIn("claude-opus-5-5", usage)


class LimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = os.path.join(self.tmp, "store")
        for sub in ("limits", "agents"):
            os.makedirs(os.path.join(self.store, sub))
        self.m = load(os.path.join(self.tmp, "home"), self.store)

    def test_five_hour_and_weekly_windows_first_with_what_the_period_took(self):
        t = 1796040000.0
        with open(os.path.join(self.store, "limits", "limits-20261130.jsonl"), "w") as f:
            for dt, five, week in ((0, 20.0, 30.0), (600, 27.0, 33.0)):
                f.write(
                    json.dumps(
                        {
                            "t": t + dt,
                            "agent": "claude",
                            "source": "task",
                            "five_hour": {"used_pct": five, "resets_at": t + 9000},
                            "seven_day": {"used_pct": week, "resets_at": t + 400000},
                        }
                    )
                    + "\n"
                )
        with open(os.path.join(self.store, "agents", "agents-20261130.jsonl"), "w") as f:
            f.write(
                json.dumps(
                    {
                        "t": t + 300,
                        "agent": "codex",
                        "input": 1,
                        "output": 1,
                        "limits": {"primary": {"used_pct": 29.0, "window_min": 10080, "resets_at": t + 5e5}},
                    }
                )
                + "\n"
            )
        refreshed = {"t": t + 650, "agent": "codex", "source": "refresh"}
        refreshed["43200min"] = {"used_pct": 2.0, "resets_at": None, "window_min": 43200}
        with open(os.path.join(self.store, "limits", "limits-20261130.jsonl"), "a") as f:
            f.write(json.dumps(refreshed) + "\n")
        lim = limits_summary(self.m, t + 100, t + 700)  # the period starts after the first reading
        self.assertEqual(lim["claude"]["five_hour"]["used_pct"], 27.0)
        self.assertEqual(lim["claude"]["five_hour"]["period_used"], 7.0)
        self.assertEqual(lim["claude"]["seven_day"]["period_used"], 3.0)
        self.assertEqual(lim["codex"]["seven_day"]["used_pct"], 29.0)
        self.assertEqual(lim["codex"]["43200min"]["used_pct"], 2.0)
        text = "\n".join(limits_text(lim))
        self.assertTrue(text.startswith("SUBSCRIPTION LIMITS"))
        self.assertIn("5 hours", text)
        self.assertIn("this period: +7%", text)
        u = usage_summary(self.m, t + 100, t + 700)
        self.assertTrue(usage_text(self.m, u, None, None).startswith("SUBSCRIPTION LIMITS"))


# The fixture's clock and paths are fixed logically; only inode numbers and the
# throw-away directory name are normalized. This golden was recorded with the
# original single-file monitor, using the same in-memory HTTP request harness.
FIXTURE_TIME = 1796040000.0
FIXTURE_SID = "1b4e28ba-2fa1-41d2-883f-0016d3cca427"
FIXTURE_TASK = "t-20261130-100000-aaaa"


def fixture_home(root):
    from pathlib import Path

    home, workers = root / "home", root / "workers"
    task = workers / FIXTURE_TASK
    t = FIXTURE_TIME - 900

    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.utime(path, (t, t))

    def line(path, *records):
        put(path, "".join(json.dumps(r) + "\n" for r in records))

    line(
        home / ".local/state/pcctl/activity.jsonl",
        {
            "t": t + 4,
            "agent": "claude",
            "key": "claude:remote-" + FIXTURE_SID[:8],
            "op": "shell",
            "d": {"cmd": "fixture gateway"},
        },
    )
    line(
        home / ".local/state/sandbox/exec.jsonl",
        {"t": t + 5, "pid": 2, "ppid": 1, "uid": 1000, "cwd": "/", "cmd": "fixture gateway"},
    )
    line(
        home / ".local/state/sandbox/usage.jsonl",
        {"t": t + 5, "dt": 5, "cpu_pct": 10, "mem": 4096, "mem_limit": 8192, "cpus": 2},
    )
    line(
        home / ".local/state/sandbox/limits.jsonl",
        {"t": t, "agent": "claude", "five_hour": {"used_pct": 12, "resets_at": t + 3600, "window_min": 300}},
    )
    line(
        task / ".local/state/pcctl/activity.jsonl",
        {"t": t + 10, "agent": "claude", "op": "shell", "key": "task", "d": {"cmd": "fixture task"}},
    )
    line(
        task / ".local/state/sandbox/exec.jsonl",
        {"t": t + 10, "pid": 7, "ppid": 1, "uid": 1000, "cwd": "/home/agent", "cmd": "fixture task"},
    )
    line(
        task / ".local/state/sandbox/usage.jsonl",
        {
            "t": t + 10,
            "dt": 5,
            "cpus": 4,
            "cpu_pct": 20,
            "cpu_cores": 0.8,
            "mem": 8192,
            "mem_limit": 16384,
            "io_r": 1024,
            "net_tx": 1024,
            "pids": 7,
            "top": [{"pid": 7, "name": "fixture", "cpu": 20, "rss": 4096, "cmd": "fixture task"}],
        },
    )
    line(
        task / ".local/state/sandbox/limits.jsonl",
        {
            "t": t + 40,
            "agent": "claude",
            "task": FIXTURE_TASK,
            "five_hour": {"used_pct": 15, "resets_at": t + 3600, "window_min": 300},
        },
    )
    from datetime import datetime, timezone

    line(
        task / ".claude/projects/example/session.jsonl",
        {
            "type": "assistant",
            "timestamp": datetime.fromtimestamp(t + 20, timezone.utc).isoformat(),
            "sessionId": "fixture",
            "message": {"id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 5, "output_tokens": 2}},
        },
    )
    put(
        task / "Videos/pcctl/terminal" / (FIXTURE_TASK + "-turn1.cast"),
        json.dumps({"version": 2, "width": 80, "height": 24})
        + "\n"
        + json.dumps([0.5, "o", "fixture output\r\n"])
        + "\n",
    )
    put(
        workers / ".launcher" / (FIXTURE_TASK + ".json"),
        json.dumps(
            {"task": FIXTURE_TASK, "starts": [t], "removed": t + 60, "container": "fixture-worker", "legacy": True}
        ),
    )
    session = home / ".local/state/pcctl/sessions" / FIXTURE_SID
    (session / "input").mkdir(parents=True)
    put(
        session / "session.json",
        json.dumps(
            {
                "id": FIXTURE_SID,
                "started": t,
                "last": t + 30,
                "calls": 1,
                "client": {"name": "fixture-client"},
                "started_at": "fixture-start",
                "last_at": "fixture-last",
                "tools": {"task": 1},
            }
        ),
    )
    line(
        session / "log/transcript.jsonl",
        {
            "n": 1,
            "tool": "task",
            "args": {"action": "start"},
            "result": [{"type": "text", "text": "Task " + FIXTURE_TASK}],
        },
    )
    put(session / "messages/transcript.md", "# Fixture\n")
    # A malformed line was already present in the old home.
    with (home / ".local/state/sandbox/usage.jsonl").open("a") as f:
        f.write("not-json\n")
    put(root / "tasks" / FIXTURE_TASK / "out" / "result.txt", "fixture result\n")
    (root / "store").mkdir()
    return {
        "SANDBOX_MONITOR_SOURCE": str(home),
        "SANDBOX_MONITOR_STORE": str(root / "store"),
        "SANDBOX_MONITOR_WORKERS": str(workers),
        "SANDBOX_MONITOR_TASKS": str(root / "tasks"),
        "SANDBOX_MONITOR_SESSIONS": str(root / "sessions"),
        "SANDBOX_DESKTOP": "0",
        "SANDBOX_PRICES": str(Path(ROOT) / "tests/fixtures/monitor-prices.json"),
        "PCCTL_ROOT": ROOT,
        "TZ": "UTC",
    }


def monitor_raw(handler, path, method="GET", key=True, headers=None, body=b""):
    import email.message
    import io

    h = object.__new__(handler)
    h.path = path
    h.command = method
    h.request_version = "HTTP/1.1"
    h.requestline = f"{method} {path} HTTP/1.1"
    h.client_address = ("192.0.2.1", 12345)
    h.close_connection = False
    h.headers = email.message.Message()
    if key:
        h.headers["Authorization"] = "Bearer fixture-key-00000000001"
    for k, v in (headers or {}).items():
        h.headers[k] = v

    class Output(io.BytesIO):
        def tell(self):
            raise OSError("not seekable")

        def seek(self, *args):
            raise OSError("not seekable")

    h.wfile = Output()
    h.rfile = io.BytesIO(body)
    getattr(h, "do_" + method)()
    return h.wfile.getvalue()


def monitor_http(root, handler, path, method="GET", key=True, headers=None, body=b""):
    raw = monitor_raw(handler, path, method, key, headers, body).decode("utf-8")
    head, sep, body = raw.partition("\r\n\r\n")
    if str(root) in body:
        # Validate the real Content-Length before normalizing the temporary path
        # (different CI environments can choose a different length for TMPDIR).
        import re

        assert f"Content-Length: {len(body.encode())}\r\n" in head + "\r\n"
        body = body.replace(str(root), "<fixture>")
        head = re.sub(r"Content-Length: \d+", f"Content-Length: {len(body.encode())}", head)
    return head + sep + body


def fixture_snapshot(root, monitor, tail, videos, agents, workers, sessions, handler):
    home = root / "home"
    for name, rel in {
        "journal": ".local/state/pcctl/activity.jsonl",
        "exec": ".local/state/sandbox/exec.jsonl",
        "usage": ".local/state/sandbox/usage.jsonl",
        "limits": ".local/state/sandbox/limits.jsonl",
    }.items():
        t = tail(name, str(home / rel))
        poll_tail(t)
        poll_tail(t)
        if t.f:
            t.f.close()
    poll_videos(videos())
    poll_agents(agents())
    w = workers()
    for n in range(1, 31):
        poll_workers(w, n)
    for m in w.machines.values():
        for t in m.tails:
            if t.f:
                t.f.close()
    poll_sessions(sessions())
    event(monitor, "fixture_event", sample=True)

    from functools import partial

    http = partial(monitor_http, root, handler)

    paths = [
        "/healthz",
        "/monitor/status",
        "/monitor/log",
        "/monitor/log?format=json",
        "/monitor/log?grep=task",
        "/monitor/exec",
        "/monitor/exec?format=json",
        "/monitor/events",
        "/monitor/usage",
        "/monitor/usage?format=json&step=10",
        "/monitor/limits",
        "/monitor/limits?format=json",
        "/monitor/usage/agents",
        "/monitor/usage/agents?by=model&format=json",
        "/monitor/sessions",
        "/monitor/stats",
        "/monitor/usage/session/" + FIXTURE_SID,
        "/monitor/usage/session/missing",
        "/monitor/replay/" + FIXTURE_SID,
        "/monitor/replay/missing",
        "/monitor/replay/..",
        "/monitor/sessions/" + FIXTURE_SID,
        "/monitor/sessions/" + FIXTURE_SID + "/terminal/" + FIXTURE_TASK + ".txt",
        "/monitor/recordings",
        "/monitor/recordings/missing.mp4",
        "/monitor/usage?step=bad",
        "/monitor/log?limit=bad",
        "/monitor/missing",
    ]
    answers = {path: http(path) for path in paths}
    answers["unauthorized"] = http("/monitor/status", key=False)
    answers["readonly"] = http("/monitor/status", method="POST")
    answers["HEAD"] = http("/monitor/sessions/" + FIXTURE_SID + "/terminal/" + FIXTURE_TASK + ".txt", method="HEAD")
    answers["range"] = http(
        "/monitor/sessions/" + FIXTURE_SID + "/terminal/" + FIXTURE_TASK + ".txt", headers={"Range": "bytes=0-6"}
    )

    import io
    import zipfile

    workspace = "/monitor/workspace/" + FIXTURE_SID + "/" + FIXTURE_TASK
    answers["workspace_roots"] = http("/monitor/sessions/" + FIXTURE_SID + "/workspace")
    answers["workspace_listing"] = http(workspace + "/out")
    answers["workspace_range"] = http(workspace + "/out/result.txt", headers={"Range": "bytes=0-6"})
    zip_response = monitor_raw(handler, "/monitor/zip/" + FIXTURE_SID + "/" + FIXTURE_TASK + "/out")
    zip_headers, zip_body = zip_response.split(b"\r\n\r\n", 1)
    with zipfile.ZipFile(io.BytesIO(zip_body)) as archive:
        answers["workspace_zip"] = {
            "headers": zip_headers.decode(),
            "members": [[member.filename, member.file_size] for member in archive.infolist()],
        }

    files = {}
    directories = []
    for folder in (root / "store", root / "sessions"):
        for p in sorted(folder.rglob("*")):
            rel = str(p.relative_to(root))
            if p.is_dir():
                directories.append(rel)
                continue
            text = p.read_text()
            if p.name == ".position":
                doc = json.loads(text)
                doc["ino"] = 0
                text = json.dumps(doc)
            elif p.name == ".state.json":
                doc = json.loads(text)
                for record in doc.values():
                    record["ino"] = 0
                text = json.dumps(doc)
            files[rel] = text.replace(str(root), "<fixture>")
    admin = {"X-API-Key": "fixture-admin-00000000001"}
    delete_path = "/monitor/sessions/" + FIXTURE_SID
    answers["admin_status"] = http("/monitor/status", headers=admin)
    answers["delete_forbidden"] = http(delete_path, method="DELETE")
    answers["delete_missing"] = http(
        "/monitor/sessions/00000000-0000-0000-0000-000000000000", method="DELETE", headers=admin
    )
    answers["delete_bad_id"] = http("/monitor/sessions/..", method="DELETE", headers=admin)
    answers["delete_other_path"] = http("/monitor/status", method="DELETE", headers=admin)
    meta_path = home / ".local/state/pcctl/sessions" / FIXTURE_SID / "session.json"
    original_meta = meta_path.read_text()
    meta_path.write_text(json.dumps(json.loads(original_meta) | {"busy": 1}))
    answers["delete_active"] = http(delete_path, method="DELETE", headers=admin)
    meta_path.write_text(original_meta)
    for rel, text in files.items():
        if rel.endswith(("/.position", "/.state.json")):
            (root / rel).write_text(text)
    answers["deleted"] = http(delete_path, method="DELETE", headers=admin)
    answers["delete_again"] = http(delete_path, method="DELETE", headers=admin)
    answers["deleted_usage"] = http("/monitor/usage/session/" + FIXTURE_SID, headers=admin)
    answers["deleted_replay"] = http("/monitor/replay/" + FIXTURE_SID, headers=admin)
    answers["deleted_file"] = http(delete_path + "/session.json", headers=admin)
    answers["deleted_list"] = http("/monitor/sessions", headers=admin)
    answers["deleted_workspace"] = http(delete_path + "/workspace", headers=admin)
    answers["deleted_zip"] = http("/monitor/zip/" + FIXTURE_SID, headers=admin)
    return {"files": files, "directories": directories, "http": answers}


class MonitorContractTest(unittest.TestCase):
    def test_headless_home_matches_original_files_and_http_answers(self):
        from pathlib import Path
        from functools import partial
        from unittest.mock import patch
        from sandboxd.monitor.http import make_handler
        from pcctl import gateway

        self.addCleanup(time.tzset)
        original_strftime = time.strftime

        def strftime(fmt, when=None):
            return original_strftime(fmt, time.localtime(FIXTURE_TIME) if when is None else when)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = fixture_home(root)
            with (
                patch.dict(os.environ, env),
                patch("time.time", return_value=FIXTURE_TIME),
                patch("time.strftime", side_effect=strftime),
                patch(
                    "shutil.disk_usage",
                    return_value=shutil._ntuple_diskusage(100_000_000_000, 20_000_000_000, 80_000_000_000),
                ),
                patch("time.sleep"),
            ):
                time.tzset()
                monitor = Monitor(Config.from_env())
                result = fixture_snapshot(
                    root,
                    monitor,
                    partial(Tail, monitor),
                    partial(Videos, monitor),
                    partial(AgentUsage, monitor),
                    partial(Workers, monitor),
                    partial(Sessions, monitor),
                    make_handler(
                        monitor,
                        gateway.Gateway({"fixture-key-00000000001": "fixture", "fixture-admin-00000000001": "admin"}),
                    ),
                )
            time.tzset()
            expected = json.loads((Path(ROOT) / "tests/golden/sandbox_monitor.json").read_text())
            self.assertEqual(result, expected)
            done = json.loads(result["files"][f"sessions/{FIXTURE_SID}/monitor.json"])
            self.assertEqual(done["video"], "none")
            self.assertEqual(done["tasks"], [FIXTURE_TASK])


class ReplayTest(unittest.TestCase):
    def setUp(self):
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.monitor = Monitor(Config.from_env(fixture_home(self.root)))
        self.folder = self.root / "sessions" / FIXTURE_SID
        shutil.copytree(self.root / "home/.local/state/pcctl/sessions" / FIXTURE_SID, self.folder)
        self.task = self.root / "store/workers" / FIXTURE_TASK
        self.task.mkdir(parents=True)
        self.start = FIXTURE_TIME - 900

    def write_lines(self, store, source, entries):
        folder = store / source
        folder.mkdir(parents=True, exist_ok=True)
        (folder / time.strftime(f"{source}-%Y%m%d.jsonl", time.localtime(self.start))).write_text(
            "".join(json.dumps(entry) + "\n" for entry in entries)
        )

    def test_segment_trims_gap_and_missing(self):
        from unittest.mock import patch

        from sandboxd.monitor.replay import segment_map
        from sandboxd.monitor.session_media import video_segments
        from sandboxd.monitor.session_usage import UsageWindow

        watch = self.task / "videos/watch"
        watch.mkdir(parents=True)
        for offset in (0, 30):
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.start + offset))
            (watch / f"watch-{stamp}.mp4").touch()
        window = UsageWindow(FIXTURE_TASK, str(self.task), self.start + 7, self.start + 35)
        with patch("sandboxd.monitor.session_media.probe_duration", return_value=10.0):
            selected = video_segments(str(self.task), self.start + 5, self.start + 37)
            self.assertEqual([(s.inpoint, s.outpoint) for s in selected], [(5.0, None), (None, 7.0)])
            self.assertEqual(
                segment_map(window),
                [
                    {"start": self.start + 5, "offset": 0.0, "duration": 5.0},
                    {"start": self.start + 30, "offset": 5.0, "duration": 7.0},
                ],
            )
        short = UsageWindow(FIXTURE_TASK, str(self.task), self.start - 2, self.start - 1.9)
        with patch("sandboxd.monitor.session_media.probe_duration", return_value=10.0):
            self.assertEqual(
                segment_map(short),
                [{"start": self.start, "offset": 0.0, "duration": 0.5}],
            )
        with patch("sandboxd.monitor.session_media.probe_duration", return_value=None):
            self.assertEqual(segment_map(window), [])
        shutil.rmtree(watch)
        self.assertEqual(segment_map(window), [])

    def test_task_video_keeps_the_turns_not_the_wait_for_a_reply(self):
        import os
        from unittest.mock import patch

        from sandboxd.monitor.replay import segment_map
        from sandboxd.monitor.session_usage import UsageWindow
        from sandboxd.monitor.task_spans import TAIL_S, task_spans

        tasks = self.root / "turns"
        folder = tasks / FIXTURE_TASK
        folder.mkdir(parents=True)
        s = self.start
        (folder / "task.json").write_text(
            json.dumps(
                {"turns": [{"n": 1, "started": s + 10}, {"n": 2, "started": s + 400}, {"n": 3, "started": s + 420}]}
            )
        )
        for n, end in ((1, s + 100), (2, s + 410)):
            (folder / f"turn-{n}.exit").touch()
            os.utime(folder / f"turn-{n}.exit", (end, end))
        # turn 3 has no exit file: it runs until the container's end; turn 2's tail runs into it
        self.assertEqual(
            task_spans(tasks, FIXTURE_TASK, s, s + 700),
            ((s + 8, s + 100 + TAIL_S), (s + 398, s + 702)),
        )
        self.assertEqual(task_spans(tasks, "t-unknown", s, s + 700), ((s - 2, s + 702),))
        watch = self.task / "videos/watch"
        watch.mkdir(parents=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(s))
        (watch / f"watch-{stamp}.mp4").touch()
        window = UsageWindow(FIXTURE_TASK, str(self.task), s, s + 700, ((s + 8, s + 20), (s + 400, s + 410)))
        with patch("sandboxd.monitor.session_media.probe_duration", return_value=900.0):
            self.assertEqual(
                segment_map(window),
                [
                    {"start": s + 8, "offset": 0.0, "duration": 12.0},
                    {"start": s + 400, "offset": 12.0, "duration": 10.0},
                ],
            )

    def test_assembly_uses_the_mapped_trim_points(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from sandboxd.monitor.replay import segment_map
        from sandboxd.monitor.session_media import video
        from sandboxd.monitor.session_usage import UsageWindow, window_spans

        watch = self.task / "videos/watch"
        watch.mkdir(parents=True)
        names = []
        for offset in (0, 30):
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.start + offset))
            path = watch / f"watch-{stamp}.mp4"
            path.touch()
            names.append(path)
        window = UsageWindow(FIXTURE_TASK, str(self.task), self.start + 7.126, self.start + 35.124)

        def concat(command, **kwargs):
            instructions = (self.folder / ".screen.mp4.txt").read_text()
            self.assertEqual(instructions, f"file '{names[0]}'\ninpoint 5.13\nfile '{names[1]}'\noutpoint 7.12\n")
            (self.folder / "video/screen.mp4.part.mp4").touch()
            self.assertIn("-c", command)
            self.assertIn("copy", command)
            return SimpleNamespace(returncode=0)

        with (
            patch("sandboxd.monitor.session_media.probe_duration", return_value=10.0),
            patch("sandboxd.monitor.session_media.subprocess.run", side_effect=concat) as run,
        ):
            mapped = segment_map(window)
            run.assert_not_called()
            result = video(self.monitor, str(self.folder), window_spans(window), window.store)
            self.assertEqual(result, "done")
            self.assertTrue((self.folder / "video/screen.mp4").exists())
            self.assertAlmostEqual(mapped[0]["duration"], 4.87)
            self.assertAlmostEqual(mapped[1]["offset"], 4.87)
            self.assertAlmostEqual(mapped[1]["duration"], 7.12)

    def test_session_own_container_is_selected(self):
        from sandboxd.monitor.replay import replay

        own = self.root / "store/workers" / ("s-" + FIXTURE_SID)
        self.write_lines(
            self.root / "store",
            "journal",
            [
                {"t": self.start + 4, "op": "shell", "d": {"cmd": "main store"}},
            ],
        )
        self.write_lines(
            own,
            "journal",
            [
                {"t": self.start + 4, "op": "shell", "d": {"cmd": "own store"}},
            ],
        )
        self.write_lines(
            own,
            "exec",
            [
                {"t": self.start + 5, "cmd": "own program"},
            ],
        )
        report = replay(self.monitor, self.folder)
        self.assertEqual(
            [e["text"] for e in report["events"]],
            ["$ own store", "own program"],
        )

    def test_replay_events_sources_scope_order_and_cap(self):
        from sandboxd.monitor.replay import replay

        t = self.start
        cmd = "x" * 2200
        self.write_lines(
            self.task,
            "journal",
            [
                {"t": t + 8, "op": "shell", "ms": 2000, "agent": "claude", "d": {"cmd": cmd}, "err": "failed"},
                {"t": t - 20, "op": "prompt", "d": {"text": "task prompt"}},
                {"t": t + 1},
            ],
        )
        self.write_lines(
            self.root / "store",
            "journal",
            [
                {"t": t + 2, "op": "click", "d": {"x": 1, "y": 2}},
                {"t": t - 10, "op": "shell", "d": {"cmd": "unrelated"}},
            ],
        )
        self.write_lines(self.task, "exec", [{"t": t + i / 1000, "cmd": f"program {i}"} for i in reversed(range(5002))])
        self.write_lines(
            self.root / "store/workers/t-20261130-100001-bbbb",
            "journal",
            [
                {"t": t + 2, "op": "shell", "d": {"cmd": "other task"}},
            ],
        )
        with (self.folder / "log/transcript.jsonl").open("a") as stream:
            stream.write(
                json.dumps(
                    {
                        "t": t + 3,
                        "tool": "task",
                        "args": {"action": "message", "message": "m" * 240},
                        "ms": 100,
                        "error": True,
                    }
                )
                + "\n"
            )
            stream.write("broken json\nnull\n")
        (self.folder / "video").mkdir()
        (self.folder / "video" / f"screen-{FIXTURE_TASK}.mp4").touch()
        (self.folder / "video" / "screen.mp4").touch()
        report = replay(self.monitor, self.folder)
        self.assertEqual(report["session"], FIXTURE_SID)
        self.assertEqual({v["task"] for v in report["videos"]}, {None, FIXTURE_TASK})
        self.assertTrue(all(v["segments"] == [] for v in report["videos"]))
        events = report["events"]
        self.assertEqual([e["t"] for e in events], sorted(e["t"] for e in events))
        journal = [e for e in events if e["source"] == "journal"]
        self.assertEqual([e["op"] for e in journal], ["prompt", "click", "shell"])
        self.assertEqual([e["task"] for e in journal], [FIXTURE_TASK, None, FIXTURE_TASK])
        self.assertEqual(journal[-1]["text"], self.monitor.journal.describe({"op": "shell", "d": {"cmd": cmd}}))
        self.assertEqual(journal[-1]["d"]["cmd"], cmd[:2000] + "… [cut]")
        self.assertEqual(journal[-1]["error"], "failed")
        self.assertEqual(journal[-1]["ms"], 2000)
        programs = [e for e in events if e["source"] == "exec"]
        self.assertEqual(len(programs), 5000)
        self.assertEqual(programs[0]["text"], "program 2")
        self.assertEqual(programs[-1]["text"], "program 5001")
        call = next(e for e in events if e["source"] == "call")
        self.assertEqual(call["text"], "task message " + "m" * 200 + "…")
        self.assertEqual(call["error"], "Call failed")
        self.assertIsNone(call["task"])


class SessionDeletionTest(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from pcctl import gateway
        from sandboxd.monitor.http import make_handler

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = fixture_home(self.root)
        self.env["SANDBOX_ADMIN_KEYS"] = "owner, admin"
        self.monitor = Monitor(Config.from_env(self.env))
        self.sessions = Sessions(self.monitor)
        self.workers = Workers(self.monitor)
        self.source = self.root / "home/.local/state/pcctl/sessions" / FIXTURE_SID
        self.folder = self.root / "sessions" / FIXTURE_SID
        shutil.copytree(self.source, self.folder)
        self.task = self.root / "store/workers" / FIXTURE_TASK
        self.own = self.root / "store/workers" / ("s-" + FIXTURE_SID)
        for store in (self.task, self.own):
            store.mkdir(parents=True)
            (store / "record").write_text("record")
        self.launcher = self.root / "workers/.launcher"
        (self.launcher / ("s-" + FIXTURE_SID + ".json")).write_text(json.dumps({"removed": FIXTURE_TIME}))
        self.other = self.root / "store/workers/t-20261130-100000-bbbb"
        self.other.mkdir()
        (self.other / "record").write_text("other")
        (self.root / "store/shared").write_text("shared")
        self.gw = gateway.Gateway({"fixture-key-00000000001": "viewer", "fixture-admin-00000000001": "owner"})
        self.handler = make_handler(self.monitor, self.gw)

    def request(self, path=None, method="DELETE", admin=True):
        path = path or "/monitor/sessions/" + FIXTURE_SID
        headers = {"X-API-Key": "fixture-admin-00000000001"} if admin else {}
        response = monitor_http(self.root, self.handler, path, method=method, headers=headers)
        return int(response.split()[1]), json.loads(response.split("\r\n\r\n", 1)[1])

    def test_deletion_removes_exclusive_stores_and_survives_restart(self):
        from sandboxd.monitor.records import all_stores

        poll_workers(self.workers, 1)
        self.sessions.seen[str(self.source / "session.json")] = (1, 1)
        status, answer = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(answer["deleted"], FIXTURE_SID)
        self.assertEqual(answer["tasks"], [FIXTURE_TASK])
        self.assertGreater(answer["bytes"], 12)
        for folder in (self.folder, self.task, self.own, self.root / "tasks" / FIXTURE_TASK):
            self.assertFalse(folder.exists())
        self.assertTrue(self.source.exists())
        self.assertTrue(self.other.exists())
        self.assertEqual((self.root / "store/shared").read_text(), "shared")
        self.assertTrue((self.launcher / (FIXTURE_TASK + ".json")).exists())
        self.assertNotIn(str(self.task), all_stores(self.monitor))
        event_doc = json.loads((self.root / "store/events.jsonl").read_text().splitlines()[-1])
        self.assertEqual(
            {key: event_doc[key] for key in ("event", "session", "key", "tasks", "bytes")},
            {"event": "session_deleted", "session": FIXTURE_SID, "key": "owner", "tasks": 1, "bytes": answer["bytes"]},
        )
        poll_workers(self.workers, 6)
        poll_sessions(self.sessions)
        self.assertNotIn(FIXTURE_TASK, self.workers.machines)
        self.assertEqual(self.sessions.seen, {})
        restarted = Monitor(Config.from_env(self.env))
        poll_workers(Workers(restarted), 1)
        poll_sessions(Sessions(restarted))
        for folder in (self.folder, self.task, self.own, self.root / "tasks" / FIXTURE_TASK):
            self.assertFalse(folder.exists())
        self.assertIn(FIXTURE_SID, restarted.deleted)

    def test_task_output_is_streamed_to_mirror_and_deleted_with_session(self):
        from unittest.mock import patch

        relative = "output/0001-task/nested/large.bin"
        source = self.source / relative
        source.parent.mkdir(parents=True)
        size = 12 * 1024 * 1024
        with source.open("wb") as stream:
            stream.seek(size - 3)
            stream.write(b"end")
        (source.parent / "file.tmp").write_bytes(b"returned file")
        (source.parent / "file.tmp.part").write_bytes(b"another returned file")
        (self.source / "log/task-copy.part").write_bytes(b"unfinished")
        copyfileobj = shutil.copyfileobj
        copied = []

        def streaming_copy(stream, output, *args):
            if os.fstat(stream.fileno()).st_size == size:
                copied.append(size)
            return copyfileobj(stream, output, *args)

        with patch("sandboxd.monitor.sessions.shutil.copyfileobj", side_effect=streaming_copy):
            poll_sessions(self.sessions)
        target = self.folder / relative
        self.assertEqual(copied, [size])
        self.assertEqual(target.stat().st_size, size)
        with target.open("rb") as stream:
            stream.seek(-3, os.SEEK_END)
            self.assertEqual(stream.read(3), b"end")
        self.assertEqual((target.parent / "file.tmp").read_bytes(), b"returned file")
        self.assertFalse((self.folder / "log/task-copy.part").exists())
        (source.parent / "file.tmp").write_bytes(b"changed")
        poll_sessions(self.sessions)
        self.assertEqual((target.parent / "file.tmp").read_bytes(), b"changed")
        self.assertEqual((target.parent / "file.tmp.part").read_bytes(), b"another returned file")
        status, answer = self.request()
        self.assertEqual(status, 200)
        self.assertGreaterEqual(answer["bytes"], size)
        self.assertFalse(target.exists())
        poll_sessions(self.sessions)
        self.assertFalse(target.exists())
        self.assertTrue(source.exists())

    def test_permissions_missing_active_and_deleted_responses(self):
        self.assertEqual(self.request(admin=False)[0], 403)
        self.assertFalse(self.request("/monitor/status", "GET", admin=False)[1]["can_delete"])
        self.assertTrue(self.request("/monitor/status", "GET")[1]["can_delete"])
        meta = json.loads((self.source / "session.json").read_text())
        (self.source / "session.json").write_text(json.dumps(meta | {"busy": 1, "busy_since": time.time()}))
        self.assertEqual(self.request()[0], 409)
        # a call left counted by a gateway stopped hours ago does not keep the session active
        stale = meta | {"busy": 1, "busy_since": time.time() - 4 * 3600}
        (self.source / "session.json").write_text(json.dumps(stale))
        self.assertFalse(self.request("/monitor/sessions", "GET")[1][0]["active"])
        (self.source / "session.json").write_text(json.dumps(meta))
        launcher_file = self.launcher / (FIXTURE_TASK + ".json")
        worker = json.loads(launcher_file.read_text())
        launcher_file.write_text("{}")
        self.assertEqual(self.request()[0], 409)
        self.assertTrue(self.request("/monitor/sessions", "GET")[1][0]["active"])
        launcher_file.write_text(json.dumps(worker))
        self.assertFalse(self.request("/monitor/sessions", "GET")[1][0]["active"])
        self.assertEqual(self.request()[0], 200)
        self.assertEqual(self.request()[0], 404)
        for path in ("/monitor/usage/session/", "/monitor/replay/", "/monitor/sessions/"):
            self.assertEqual(self.request(path + FIXTURE_SID, "GET")[0], 404)
        self.assertEqual(self.request("/monitor/sessions", "GET")[1], [])

    def rename(self, body, path=None, admin=True):
        path = path or "/monitor/sessions/" + FIXTURE_SID + "/name"
        headers = {"X-API-Key": "fixture-admin-00000000001"} if admin else {}
        headers["Content-Length"] = str(len(body))
        response = monitor_http(self.root, self.handler, path, method="PUT", headers=headers, body=body)
        return int(response.split()[1]), json.loads(response.split("\r\n\r\n", 1)[1])

    def test_a_session_is_named_renamed_and_unnamed(self):
        def listed():
            return self.request("/monitor/sessions", "GET")[1][0].get("name")

        self.assertIsNone(listed())
        self.assertEqual(
            self.rename(json.dumps({"name": "  Banca Castelfranco 3D è "}).encode()),
            (200, {"session": FIXTURE_SID, "name": "Banca Castelfranco 3D è"}),
        )
        self.assertEqual(listed(), "Banca Castelfranco 3D è")
        (self.source / "name.json").write_text(json.dumps({"name": "from the sandbox"}))
        poll_sessions(self.sessions)
        self.assertEqual(listed(), "Banca Castelfranco 3D è")
        self.assertEqual(self.rename(b'{"name": ""}'), (200, {"session": FIXTURE_SID, "name": None}))
        self.assertIsNone(listed())
        (self.folder / "name.json").write_text("damaged")
        self.assertIsNone(listed())

    def test_a_name_is_refused_with_its_reason(self):
        good = b'{"name": "x"}'
        self.assertEqual(self.rename(good, admin=False)[0], 403)
        for body in (b"", b"[]", b"no", b'{"name": 3}', b'{"name": "a\\nb"}', json.dumps({"name": "x" * 81}).encode()):
            with self.subTest(body=body):
                self.assertEqual(self.rename(body)[0], 400)
        self.assertEqual(self.rename(b" " * 5000)[0], 400)
        self.assertEqual(self.rename(good, "/monitor/sessions/%2e%2e/name")[0], 400)
        self.assertEqual(self.rename(good, "/monitor/sessions/00000000-0000-0000-0000-000000000000/name")[0], 404)
        self.assertEqual(self.rename(good, "/monitor/sessions/" + FIXTURE_SID)[0], 405)
        self.assertEqual(self.request()[0], 200)
        self.assertEqual(self.rename(good)[0], 404)

    def test_paths_and_shared_task_are_protected(self):
        from pathlib import Path

        self.assertEqual(self.request("/monitor/sessions/%2e%2e")[0], 400)
        self.assertEqual(self.request("/monitor/sessions/" + FIXTURE_SID + "/session.json")[0], 400)
        shutil.rmtree(self.task)
        self.task.symlink_to(self.other, target_is_directory=True)
        self.assertEqual(self.request()[0], 400)
        self.assertTrue(self.other.exists())
        self.task.unlink()
        self.task.mkdir()
        (self.folder / "external").symlink_to(self.other, target_is_directory=True)
        other_session = self.folder.with_name("00000000-0000-0000-0000-000000000001")
        shutil.copytree(self.folder, other_session, symlinks=True)
        self.assertEqual(self.request()[1]["tasks"], [])
        self.assertTrue(self.task.exists())
        self.assertTrue((self.root / "tasks" / FIXTURE_TASK).exists())
        self.assertTrue(other_session.exists())
        self.assertTrue((self.other / "record").exists())
        self.assertTrue(Path(self.monitor.config.store).exists())

    def test_task_folders_are_removed_without_touching_worker_homes(self):
        workspace = self.root / "tasks" / FIXTURE_TASK
        own_home = self.root / "workers" / ("s-" + FIXTURE_SID)
        own_home.mkdir()
        (own_home / ".login").write_text("private")
        (workspace / "external").symlink_to(own_home, target_is_directory=True)
        os.mkfifo(workspace / "fifo")
        size = sum(path.stat().st_size for path in workspace.rglob("*") if path.is_file() and not path.is_symlink())
        from sandboxd.monitor.deletions import deletion_paths, record_bytes

        mirrored = sum(
            record_bytes(path) for path in deletion_paths(self.monitor.config, FIXTURE_SID, ()) + [self.task]
        )
        status, answer = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(answer["bytes"], mirrored + size)
        self.assertFalse(workspace.exists())
        self.assertEqual((own_home / ".login").read_text(), "private")

    def test_symlinked_task_root_is_refused(self):
        workspace = self.root / "tasks" / FIXTURE_TASK
        shutil.rmtree(workspace)
        workspace.symlink_to(self.other, target_is_directory=True)
        self.assertEqual(self.request()[0], 400)
        self.assertTrue(self.other.exists())
        self.assertTrue(self.folder.exists())

    def test_partial_failure_is_hidden_and_retried_after_restart(self):
        from unittest.mock import patch
        from sandboxd.monitor.http import make_handler
        from sandboxd.monitor.records import all_stores

        poll_workers(self.workers, 1)
        poll_workers(self.workers, 10)
        self.assertEqual(len(agent_summary(self.monitor, None, None)[0]), 1)
        original = shutil.rmtree

        def fail_worker(path, *args, **kwargs):
            if path == self.task:
                raise PermissionError("fixture")
            return original(path, *args, **kwargs)

        with patch("shutil.rmtree", side_effect=fail_worker):
            self.assertEqual(self.request()[0], 500)
            self.assertEqual(self.request()[0], 404)
            self.assertEqual(self.request("/monitor/sessions", "GET")[1], [])
            self.assertNotIn(str(self.task), all_stores(self.monitor))
            self.assertEqual(agent_summary(self.monitor, None, None)[0], [])
        restarted = Monitor(Config.from_env(self.env))
        self.handler = make_handler(restarted, self.gw)
        self.assertEqual(self.request()[0], 404)
        poll_workers(Workers(restarted), 1)
        poll_sessions(Sessions(restarted))
        self.assertFalse(self.task.exists())
        self.assertFalse(self.folder.exists())
        self.assertFalse(restarted.deleted[FIXTURE_SID].pending)
        events = [json.loads(line) for line in (self.root / "store/events.jsonl").read_text().splitlines()]
        self.assertEqual(sum(event["event"] == "session_deleted" for event in events), 1)

    def test_task_listing_and_message_text_do_not_assign_another_worker(self):
        transcript = self.folder / "log/transcript.jsonl"
        with transcript.open("a") as stream:
            stream.write(json.dumps({"tool": "task", "args": {"action": "list"}, "result": self.other.name}) + "\n")
            stream.write(
                json.dumps(
                    {
                        "tool": "task",
                        "args": {"action": "start", "message": f"See {self.other.name}"},
                        "result": [{"type": "text", "text": f"Task {FIXTURE_TASK} · mentions {self.other.name}"}],
                    }
                )
                + "\n"
            )
        status, answer = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(answer["tasks"], [FIXTURE_TASK])
        self.assertTrue(self.other.exists())


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from pcctl import gateway
        from sandboxd.monitor.http import make_handler

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.monitor = Monitor(Config.from_env(fixture_home(self.root)))
        self.record = self.root / "sessions" / FIXTURE_SID
        shutil.copytree(self.root / "home/.local/state/pcctl/sessions" / FIXTURE_SID, self.record)
        self.task = self.root / "tasks" / FIXTURE_TASK
        self.home = self.root / "workers" / ("s-" + FIXTURE_SID)
        self.work = self.home / "work"
        self.work.mkdir(parents=True)
        (self.home / ".login").write_text("private fixture")
        (self.work / "script.py").write_text("print(1)\n")
        (self.task / "out" / "image.png").write_bytes(b"fixture image")
        (self.task / "out" / "model.blend").write_bytes(b"fixture model")
        (self.task / "out" / "empty").mkdir()
        self.handler = make_handler(self.monitor, gateway.Gateway({"fixture-key-00000000001": "viewer"}))
        self.workspace = "/monitor/workspace/" + FIXTURE_SID
        self.zip = "/monitor/zip/" + FIXTURE_SID

    def request(self, path, **kwargs):
        raw = monitor_raw(self.handler, path, **kwargs)
        headers, body = raw.split(b"\r\n\r\n", 1)
        return int(headers.split()[1]), headers.decode(), body

    def archive(self, path):
        import io
        import zipfile

        status, headers, body = self.request(path)
        self.assertEqual(status, 200)
        self.assertIn("Content-Type: application/zip", headers)
        self.assertIn("Connection: close", headers)
        self.assertNotIn("Content-Length:", headers)
        return zipfile.ZipFile(io.BytesIO(body))

    def test_roots_listing_and_range(self):
        status, headers, body = self.request("/monitor/sessions/" + FIXTURE_SID + "/workspace")
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body),
            [
                {"name": FIXTURE_TASK, "kind": "task", "path": str(self.task), "size": 41, "files": 3},
                {"name": "session", "kind": "session", "path": str(self.work), "size": 9, "files": 1},
            ],
        )
        status, headers, body = self.request(self.workspace + "/session")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["entries"], [{"name": "script.py", "dir": False, "size": 9}])
        url = self.workspace + "/" + FIXTURE_TASK + "/out/result.txt"
        status, headers, body = self.request(url, headers={"Range": "bytes=0-6"})
        self.assertEqual((status, body), (206, b"fixture"))
        self.assertIn("Content-Range: bytes 0-6/15", headers)
        self.assertIn("Content-Type: text/plain", headers)
        self.assertEqual(self.request(url, method="HEAD")[2], b"")
        self.assertEqual(self.request(url, key=False)[0], 401)
        self.assertEqual(self.request(self.zip, key=False)[0], 401)
        self.assertEqual(self.request(self.workspace + "/unknown")[0], 404)

    def test_archives_and_missing_files(self):
        import zipfile
        from unittest.mock import patch
        from contextlib import contextmanager
        from sandboxd.monitor.workspace_paths import open_child

        @contextmanager
        def unavailable(parent, name):
            if name == "missing.txt":
                raise PermissionError("fixture")
            with open_child(parent, name) as fd:
                yield fd

        (self.task / "out" / "missing.txt").write_text("unreadable")
        (self.task / "out" / "notes #1.txt").write_text("notes")
        with patch("sandboxd.monitor.workspace_zip.open_child", side_effect=unavailable):
            with self.archive(self.zip) as archive:
                self.assertEqual(archive.read("workspace/session/script.py"), b"print(1)\n")
                self.assertIn("record/session.json", archive.namelist())
                base = "workspace/" + FIXTURE_TASK + "/out/"
                self.assertIn(base + "empty/", archive.namelist())
                self.assertEqual(archive.getinfo(base + "image.png").compress_type, zipfile.ZIP_STORED)
                self.assertEqual(archive.getinfo(base + "model.blend").compress_type, zipfile.ZIP_STORED)
                self.assertEqual(archive.getinfo(base + "result.txt").compress_type, zipfile.ZIP_DEFLATED)
                self.assertEqual(archive.read(base + "notes #1.txt"), b"notes")
                self.assertEqual(archive.read("MISSING.txt").decode(), base + "missing.txt\n")
                self.assertNotIn(base + "missing.txt", archive.namelist())
                self.assertEqual(archive.namelist()[-1], "MISSING.txt")
                self.assertIsNone(archive.testzip())
        with self.archive(self.zip + "/" + FIXTURE_TASK + "/out") as archive:
            self.assertIn("out/result.txt", archive.namelist())
        with self.archive(self.zip + "/record/log") as archive:
            self.assertIn("log/transcript.jsonl", archive.namelist())
        self.assertEqual(self.request(self.zip + "/" + FIXTURE_TASK + "/out/result.txt")[0], 404)
        status, headers, body = self.request(self.zip, method="HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertIn('filename="session-' + FIXTURE_SID[:8] + '.zip"', headers)

    def test_unsafe_entries_are_not_downloaded(self):
        from urllib.parse import quote

        (self.work / "link.txt").symlink_to(self.home / ".login")
        (self.work / "linked-folder").symlink_to(self.home, target_is_directory=True)
        os.mkfifo(self.work / "fifo")
        os.link(self.home / ".login", self.work / "hardlink")
        (self.work / "note:odd.txt").write_text("odd")
        (self.record / "external").symlink_to(self.home / ".login")
        status, headers, body = self.request(self.workspace + "/session")
        self.assertEqual(status, 200)
        self.assertEqual({entry["name"] for entry in json.loads(body)["entries"]}, {"script.py", "note:odd.txt"})
        for name in ("link.txt", "linked-folder", "fifo", "hardlink", "%2e%2e", "%00", "%2Fscript.py"):
            self.assertEqual(self.request(self.workspace + "/session/" + name)[0], 404)
        self.assertEqual(self.request("/monitor/sessions/" + FIXTURE_SID + "/external")[0], 404)
        self.assertEqual(self.request(self.workspace + "/session/" + quote("note:odd.txt"))[2], b"odd")
        with self.archive(self.zip) as archive:
            names = archive.namelist()
            self.assertIn("workspace/session/script.py", names)
            self.assertFalse(
                any(
                    name.endswith(("/link.txt", "/hardlink", "/linked-folder/", "/fifo", "/external", "/note:odd.txt"))
                    for name in names
                )
            )
            self.assertIn(b"note:odd.txt", archive.read("MISSING.txt"))
        self.assertEqual(self.request(self.zip + "/session/linked-folder")[0], 404)

    def test_workspace_only_task_and_empty_roots(self):
        shutil.rmtree(self.root / "workers" / FIXTURE_TASK)
        shutil.rmtree(self.home)
        path = "/monitor/sessions/" + FIXTURE_SID + "/workspace"
        self.assertEqual([root["name"] for root in json.loads(self.request(path)[2])], [FIXTURE_TASK])
        shutil.rmtree(self.task)
        self.assertEqual(json.loads(self.request(path)[2]), [])
        with self.archive(self.zip) as archive:
            self.assertIn("record/session.json", archive.namelist())
            self.assertFalse(any(name.startswith("workspace/") for name in archive.namelist()))

    def test_session_mirror_ignores_links_and_special_files(self):
        source = self.root / "home/.local/state/pcctl/sessions" / FIXTURE_SID
        (source / "linked").symlink_to(self.home / ".login")
        os.mkfifo(source / "fifo")
        poll_sessions(Sessions(self.monitor))
        self.assertFalse((self.record / "linked").exists())
        self.assertFalse((self.record / "fifo").exists())
        with self.archive(self.zip) as archive:
            self.assertNotIn("record/linked", archive.namelist())
            self.assertNotIn("record/fifo", archive.namelist())


def stats_period(since=None, until=None, keys=(), since_text=None, until_text=None):
    from sandboxd.monitor.stats import Period

    return Period(since, until, frozenset(keys), since_text, until_text)


class StatsTest(unittest.TestCase):
    def setUp(self):
        from pathlib import Path

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.monitor = Monitor(Config.from_env(fixture_home(self.root)))
        self.sessions = Path(self.monitor.config.sessions)

    def session(self, sid, started, duration, runs=None, *, completed=True, key="alpha"):
        from datetime import datetime

        from sandboxd.monitor.session_usage import totals

        folder = self.sessions / sid
        (folder / "log").mkdir(parents=True, exist_ok=True)
        start = datetime.fromisoformat(started).timestamp()
        (folder / "session.json").write_text(json.dumps({"started": start, "last": start + duration, "key": key}))
        if completed:
            (folder / "monitor.json").write_text(json.dumps({"for_last": start + duration, "video": "none"}))
        if runs is not None:
            (folder / "log/usage.json").write_text(
                json.dumps(
                    {
                        "started": started,
                        "duration_s": duration,
                        "total": totals(runs, duration),
                        "runs": runs,
                        "key": key,
                    }
                )
            )
        return folder

    def run_usage(self, harness, model, effort, cost, duration, requests=1):
        return {
            "harness": harness,
            "model": model,
            "effort": effort,
            "cost_usd": cost,
            "duration_s": duration,
            "requests": requests,
            "tokens": {"input": requests * 10, "cache_read": 1, "cache_write": 2, "output": 3},
        }

    def fixture(self):
        self.session(
            "first",
            "2026-12-03T23:30:00+00:00",
            200,
            [
                self.run_usage("codex", "model-a", "high", 2, 60, 2),
                self.run_usage("codex", "model-a", None, 1, 30),
                self.run_usage("claude-code", "model-b", None, None, 100, 3),
            ],
        )
        self.session(
            "second", "2026-12-05T12:00:00+00:00", 400, [self.run_usage("codex", "model-a", "high", 3, 120)], key="beta"
        )
        self.session("legacy", "2026-12-04T12:00:00+00:00", 100)
        self.session("active", "2026-12-05T12:00:00+00:00", 100, completed=False)
        self.session(
            "deleted", "2026-12-05T12:00:00+00:00", 600, [self.run_usage("codex", "deleted-model", None, 100, 500)]
        )
        from sandboxd.monitor.deletions import Deletion

        self.monitor.deleted["deleted"] = Deletion((), "fixture", 0)

    def test_aggregation_period_and_local_days(self):
        from unittest.mock import patch
        from sandboxd.monitor.stats import session_stats

        self.fixture()
        self.addCleanup(time.tzset)
        with patch.dict(os.environ, {"TZ": "Europe/Rome"}):
            time.tzset()
            report = session_stats(self.monitor, stats_period())
            self.assertEqual(report["sessions"], 2)
            self.assertEqual(report["sessions_without_usage"], 1)
            self.assertEqual(
                report["total"],
                {
                    "cost_usd": 6,
                    "duration_s": 600,
                    "requests": 7,
                    "tokens": {"input": 70, "cache_read": 4, "cache_write": 8, "output": 12},
                    "avg_cost_per_session": 3,
                    "avg_duration_s": 300,
                },
            )
            a, b = report["models"]
            self.assertEqual(
                a,
                {
                    "harness": "codex",
                    "model": "model-a",
                    "sessions": 2,
                    "runs": 3,
                    "requests": 4,
                    "tokens": {"input": 40, "cache_read": 3, "cache_write": 6, "output": 9},
                    "cost_usd": 6,
                    "avg_cost_per_session": 3,
                    "avg_duration_s": 70,
                    "efforts": {"high": 2, "unknown": 1},
                    "share_of_cost": 1,
                    "cost_unknown_runs": 0,
                },
            )
            self.assertEqual(b["cost_unknown_runs"], 1)
            self.assertEqual(b["cost_usd"], 0)
            self.assertEqual(b["sessions"], 1)
            self.assertEqual(
                report["harnesses"][0],
                {
                    "harness": "codex",
                    "sessions": 2,
                    "runs": 3,
                    "cost_usd": 6,
                    "avg_cost_per_session": 3,
                },
            )
            self.assertEqual(
                report["days"],
                [
                    {"date": "2026-12-04", "sessions": 1, "cost_usd": 3, "duration_s": 200},
                    {"date": "2026-12-05", "sessions": 1, "cost_usd": 3, "duration_s": 400},
                ],
            )
            second, first = report["session_list"]
            self.assertEqual((second["id"], first["id"]), ("second", "first"))
            self.assertEqual(sorted([second["models"], first["models"]]), [["model-a"], ["model-a", "model-b"]])
            self.assertEqual(second["duration_s"], 400)
            self.assertEqual(
                sum(row["tokens"]["input"] for row in report["session_list"]), report["total"]["tokens"]["input"]
            )
            self.assertEqual(sum(row["requests"] for row in report["session_list"]), report["total"]["requests"])
            since = self.monitor.journal.parse_when("2026-12-05")
            recent = session_stats(self.monitor, stats_period(since, since_text="2026-12-05"))
            self.assertEqual(recent["sessions"], 1)
            self.assertEqual(recent["sessions_without_usage"], 0)
            self.assertEqual(recent["total"]["avg_duration_s"], 400)
            self.assertEqual(recent["since"], "2026-12-05")
        time.tzset()

    def test_until_and_key_filters(self):
        from sandboxd.monitor.stats import session_stats

        self.fixture()
        everything = session_stats(self.monitor, stats_period())
        self.assertEqual(everything["keys"], [{"name": "alpha", "sessions": 2}, {"name": "beta", "sessions": 1}])
        self.assertIsNone(everything["key"])
        alpha = session_stats(self.monitor, stats_period(keys={"alpha"}))
        self.assertEqual((alpha["sessions"], alpha["sessions_without_usage"], alpha["key"]), (1, 1, ["alpha"]))
        self.assertEqual(alpha["keys"], everything["keys"])
        both = session_stats(self.monitor, stats_period(keys={"alpha", "beta"}))
        self.assertEqual(both["sessions"], 2)
        from datetime import datetime

        end = datetime.fromisoformat("2026-12-05T12:00:00+00:00").timestamp()
        before = session_stats(self.monitor, stats_period(until=end, until_text="2026-12-05 12:00"))
        self.assertEqual((before["sessions"], before["until"]), (1, "2026-12-05 12:00"))
        self.assertEqual(before["keys"], [{"name": "alpha", "sessions": 2}])
        window = session_stats(self.monitor, stats_period(end, end + 1, {"beta"}))
        self.assertEqual([(row["id"], row["key"]) for row in window["session_list"]], [("second", "beta")])
        self.assertEqual(session_stats(self.monitor, stats_period(end, end + 1, {"alpha"}))["sessions"], 0)

    def test_cache_refresh_and_deleted_pruning(self):
        from pathlib import Path
        from unittest.mock import patch
        from sandboxd.monitor.stats import session_stats
        from sandboxd.monitor.deletions import Deletion

        self.fixture()
        original = Path.read_text
        reads = []

        def read_text(path, *args, **kwargs):
            reads.append(path)
            return original(path, *args, **kwargs)

        with patch.object(Path, "read_text", read_text):
            first = session_stats(self.monitor, stats_period())
            reads.clear()
            self.assertEqual(session_stats(self.monitor, stats_period()), first)
            self.assertEqual(reads, [])
            path = self.sessions / "first/log/usage.json"
            doc = json.loads(original(path))
            doc["runs"][0]["cost_usd"] = 4
            before = path.stat()
            path.write_text(json.dumps(doc))
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
            self.assertEqual(session_stats(self.monitor, stats_period())["total"]["cost_usd"], 8)
            self.assertEqual(reads, [path])
            self.monitor.deleted["first"] = Deletion((), "fixture", 0)
            self.assertEqual(session_stats(self.monitor, stats_period())["sessions"], 1)
            self.assertNotIn(self.sessions / "first", self.monitor.stats_cache)

    def test_session_list_complete_and_empty_period(self):
        from sandboxd.monitor.stats import session_stats

        for n in range(12):
            self.session(
                f"session-{n}",
                "2026-12-05T12:00:00+00:00",
                100 - n,
                [self.run_usage("codex", "model", None, n, 1)],
            )
        report = session_stats(self.monitor, stats_period())
        self.assertEqual(sorted(r["id"] for r in report["session_list"]), sorted(f"session-{n}" for n in range(12)))
        self.assertEqual(report["sessions"], 12)
        empty = session_stats(
            self.monitor, stats_period(self.monitor.journal.parse_when("2026-12-06"), since_text="2026-12-06")
        )
        self.assertEqual(empty["sessions"], 0)
        self.assertEqual(empty["total"]["avg_cost_per_session"], 0)
        self.assertEqual(empty["models"], [])
        self.assertEqual(empty["days"], [])
        self.assertEqual(empty["session_list"], [])

    def test_resumed_session_waits_for_next_report_and_corrupt_cache_is_skipped(self):
        from sandboxd.monitor.stats import session_stats

        self.fixture()
        folder = self.sessions / "first"
        meta_path = folder / "session.json"
        usage_path = folder / "log/usage.json"
        meta = json.loads(meta_path.read_text())
        usage = json.loads(usage_path.read_text())
        self.assertEqual(session_stats(self.monitor, stats_period())["sessions"], 2)
        meta["busy"] = 1
        meta_path.write_text(json.dumps(meta))
        mtime = usage_path.stat().st_mtime_ns + 1_000_000_000
        os.utime(meta_path, ns=(mtime, mtime))
        self.assertEqual(session_stats(self.monitor, stats_period())["sessions"], 1)
        meta.update(busy=0, last=meta["last"] + 10)
        meta_path.write_text(json.dumps(meta))
        os.utime(meta_path, ns=(mtime + 1, mtime + 1))
        self.assertEqual(session_stats(self.monitor, stats_period())["sessions"], 1)
        usage["total"]["duration_s"] += 10
        usage_path.write_text(json.dumps(usage))
        os.utime(usage_path, ns=(mtime + 2, mtime + 2))
        self.assertEqual(session_stats(self.monitor, stats_period())["sessions"], 2)
        usage_path.write_text("{")
        os.utime(usage_path, ns=(mtime + 3, mtime + 3))
        report = session_stats(self.monitor, stats_period())
        self.assertEqual(report["sessions"], 1)
        self.assertEqual(report["sessions_without_usage"], 2)

    def test_http_period_and_authentication(self):
        from unittest.mock import patch
        from sandboxd.monitor.http import make_handler
        from pcctl import gateway

        self.fixture()
        handler = make_handler(self.monitor, gateway.Gateway({"fixture-key-00000000001": "fixture"}))
        with patch("time.time", return_value=1796515200):
            for period in ("7d", "30d"):
                raw = monitor_raw(handler, "/monitor/stats?since=" + period)
                self.assertTrue(raw.startswith(b"HTTP/1.1 200 OK"))
                report = json.loads(raw.split(b"\r\n\r\n", 1)[1])
                self.assertEqual(report["since"], period)
                self.assertEqual(report["sessions"], 2)
        self.assertTrue(monitor_raw(handler, "/monitor/stats?since=bad").startswith(b"HTTP/1.1 400"))
        self.assertTrue(monitor_raw(handler, "/monitor/stats", key=False).startswith(b"HTTP/1.1 401"))


class RepricingTest(unittest.TestCase):
    def test_reprice_batches_pending_and_agent_summary(self):
        from dataclasses import replace
        from pathlib import Path
        from hashlib import sha256
        from sandboxd.common import atomic_json
        from sandboxd.monitor.session_usage import session_usage
        from sandboxd.monitor.stats import session_stats

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = Config.from_env(
            {
                "SANDBOX_MONITOR_SOURCE": str(root / "home"),
                "SANDBOX_MONITOR_STORE": str(root / "store"),
                "SANDBOX_MONITOR_WORKERS": str(root / "workers"),
                "PCCTL_ROOT": ROOT,
            }
        )
        prices = root / "prices.json"
        config = replace(config, prices=str(prices))
        atomic_json(prices, {"gpt-6.1-terra": {"input": 1, "output": 5}})
        monitor = Monitor(config)
        sessions = Sessions(monitor)
        start = time.time() - 3600
        agents = Path(config.store) / "agents"
        agents.mkdir(parents=True)
        day = time.strftime("%Y%m%d", time.localtime(start))
        (agents / f"agents-{day}.jsonl").write_text(
            json.dumps(
                {
                    "agent": "codex",
                    "session": "fixture",
                    "model": "gpt-6.1-terra",
                    "t": start + 2,
                    "input": 1000000,
                    "output": 0,
                }
            )
            + "\n"
        )
        folders = []
        digest = sha256(prices.read_bytes()).hexdigest()
        for index in range(23):
            folder = Path(config.sessions) / f"session-{index:02}"
            (folder / "log").mkdir(parents=True)
            atomic_json(folder / "session.json", {"started": start, "last": start + 10})
            atomic_json(folder / "monitor.json", {"for_last": start + 10, "video": "none"})
            report = session_usage(monitor, folder)
            self.assertEqual(report["prices"], digest)
            self.assertEqual(report["total"]["cost_usd"], 1)
            if index == 1:
                report.pop("prices")  # a cache from a previous release
            atomic_json(folder / "log/usage.json", report)
            folders.append(folder)
        (folders[0] / "session.json").write_text("invalid")
        atomic_json(prices, {"_about": "updated 2026-12-05", "gpt-6.1-terra": {"input": 3, "output": 5}})
        new_digest = sha256(prices.read_bytes()).hexdigest()
        self.assertEqual(session_stats(monitor, stats_period())["prices"], {"updated": "2026-12-05", "pending": 23})
        from sandboxd.monitor.http import make_handler
        from pcctl import gateway

        handler = make_handler(monitor, gateway.Gateway({"fixture-key-00000000001": "fixture"}))
        raw = monitor_raw(handler, "/monitor/usage/agents?by=model&format=json")
        response = json.loads(raw.split(b"\r\n\r\n", 1)[1])
        self.assertEqual(response["rows"][0]["cost_usd"], 3)
        poll_sessions(sessions)
        # One corrupt session must not prevent the rest of the batch from succeeding.
        self.assertEqual(session_stats(monitor, stats_period())["prices"]["pending"], 4)
        poll_sessions(sessions)
        self.assertEqual(session_stats(monitor, stats_period())["prices"]["pending"], 1)
        for folder in folders[1:]:
            report = json.loads((folder / "log/usage.json").read_text())
            self.assertEqual(report["prices"], new_digest)
            self.assertEqual(report["total"]["cost_usd"], 3)

    def test_digest_cache_reuses_stat_and_observes_replacement(self):
        from pathlib import Path
        from hashlib import sha256
        from unittest.mock import patch
        from sandboxd.common import atomic_json
        from sandboxd.monitor.prices import PriceCache, current_prices

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "prices.json"
        atomic_json(path, {"gpt-6.1-terra": {"input": 1, "output": 5}})
        cache = PriceCache()
        with patch("sandboxd.monitor.prices.hashlib.sha256", wraps=sha256) as checksum:
            first = current_prices(cache, path)
            self.assertEqual(first.digest, sha256(path.read_bytes()).hexdigest())
            self.assertIs(current_prices(cache, path), first)
            self.assertEqual(checksum.call_count, 1)
            atomic_json(path, {"gpt-6.1-terra": {"input": 2, "output": 5}})
            second = current_prices(cache, path)
            self.assertNotEqual(second.digest, first.digest)
            self.assertEqual(checksum.call_count, 2)
