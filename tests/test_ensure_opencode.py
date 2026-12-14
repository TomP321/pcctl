"""pcctl ensure for OpenCode: registration, plugin and note in a throw-away home."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from pcctl.ensure.configuration import load
from pcctl.ensure.opencode import ensure_opencode
from pcctl.ensure.report import Report


class EnsureOpenCodeTest(unittest.TestCase):
    def settings(self, home: Path):
        folder = home / ".config" / "opencode"
        return replace(
            load(),
            path="",
            base=replace(load().base, home=home),
            opencode_dir=folder,
            opencode_json=folder / "opencode.json",
            opencode_plugin=folder / "plugins" / "pcctl.js",
            opencode_md=folder / "AGENTS.md",
        )

    def test_absent_opencode_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(Path(directory))
            report = Report()
            ensure_opencode(settings, report)
            self.assertEqual(report.lines, [("note", "OpenCode: not installed, skipped")])
            self.assertFalse(settings.opencode_dir.exists())

    def test_registers_beside_what_is_there_and_then_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(Path(directory))
            settings.opencode_dir.mkdir(parents=True)
            mine = {"model": "a/b", "mcp": {"servers": {"pc": {"disabled": True, "timeout": 9}, "other": {}}}}
            settings.opencode_json.write_text(json.dumps(mine))
            report = Report()
            ensure_opencode(settings, report)
            written = json.loads(settings.opencode_json.read_text())
            entry = written["mcp"]["servers"]["pc"]
            self.assertEqual((written["model"], written["mcp"]["servers"]["other"]), ("a/b", {}))
            self.assertEqual((entry["command"][1], entry["timeout"], "disabled" in entry), ("mcp", 9, False))
            self.assertIn(str(settings.base.bin), settings.opencode_plugin.read_text())
            self.assertIn("pcctl:begin", settings.opencode_md.read_text())
            again = Report()
            ensure_opencode(settings, again)
            self.assertEqual((report.problems, len(report.changed), again.changed), ([], 3, []))

    def test_the_registration_follows_the_setting_for_the_screenshot_after_each_action(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            quiet = self.settings(Path(directory))
            quiet.opencode_dir.mkdir(parents=True)
            eager = replace(
                quiet, base=replace(quiet.base, settings={**quiet.base.settings, "opencode_feedback_screenshot": True})
            )
            for settings, wanted, changes in ((quiet, "0", 3), (eager, "1", 1), (eager, "1", 0), (quiet, "0", 1)):
                report = Report()
                ensure_opencode(settings, report)
                entry = json.loads(quiet.opencode_json.read_text())["mcp"]["servers"]["pc"]
                self.assertEqual(entry["environment"], {"PCCTL_FEEDBACK_SCREENSHOT": wanted})
                self.assertEqual((report.problems, len(report.changed)), ([], changes))

    def test_a_config_with_comments_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(Path(directory))
            settings.opencode_dir.mkdir(parents=True)
            commented = settings.opencode_json.with_suffix(".jsonc")
            commented.write_text('{\n  // mine\n  "model": "a/b"\n}\n')
            report = Report()
            ensure_opencode(settings, report)
            self.assertEqual(commented.read_text(), '{\n  // mine\n  "model": "a/b"\n}\n')
            self.assertEqual(len(report.problems), 1)
            self.assertTrue(settings.opencode_plugin.exists())


if __name__ == "__main__":
    unittest.main()
