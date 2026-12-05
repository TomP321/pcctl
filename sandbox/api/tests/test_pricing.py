"""Exercise the standard-library price refresh with a local source."""

import json
import stat
import tempfile
import unittest
from pathlib import Path

from sandboxapi.pricing import PricingError, read_source, refresh, select_prices

SOURCE = Path(__file__).with_name("litellm-prices.json")


class PricingTest(unittest.TestCase):
    def test_selection(self):
        source = read_source(str(SOURCE))
        source.update(
            {
                "us.anthropic.claude-opus-5-5": source["claude-opus-5-5"],
                "gpt-responses": {**source["gpt-6.1-terra"], "mode": "responses"},
                "gpt-unpriced": {"litellm_provider": "openai", "mode": "chat", "input_cost_per_token": 1},
                "gpt-embedding": {"litellm_provider": "openai", "mode": "embedding"},
                "azure/gpt-6.1-terra": source["gpt-6.1-terra"],
                "gpt-other-provider": {**source["gpt-6.1-terra"], "litellm_provider": "azure"},
            }
        )
        selected = select_prices(source)
        self.assertEqual(set(selected), {"gpt-6.1-terra", "claude-opus-5-5", "gpt-6.2-sol", "gpt-responses"})
        self.assertEqual(
            selected["gpt-6.1-terra"], {"input": 1, "output": 5, "cache_read": 0.05, "cache_write_5m": 1.25}
        )
        self.assertEqual(selected["claude-opus-5-5"]["cache_write_1h"], 8)

    def test_dry_run_merge_and_idempotency(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.json"
            old = {"gpt-6.1-terra": {"input": 2, "output": 5, "cache_write_1h": 9}, "custom": {"input": 1, "output": 2}}
            path.write_text(json.dumps(old))
            before = path.read_bytes(), path.stat().st_mtime_ns
            report = refresh(path, str(SOURCE), dry_run=True)
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
            self.assertEqual(report.kept, ("custom",))
            self.assertEqual([model.model for model in report.added], ["claude-opus-5-5", "gpt-6.2-sol"])
            self.assertEqual(report.changed_models[0].fields["input"], (2, 1))
            self.assertEqual(report.changed_models[0].fields["cache_write_1h"], (9, None))
            self.assertTrue(report.changed)
            self.assertIsNotNone(report.updated)
            self.assertEqual(refresh(path, str(SOURCE)), report)
            current = json.loads(path.read_text())
            self.assertEqual(current["custom"], old["custom"])
            self.assertEqual(current["gpt-6.1-terra"]["input"], 1)
            self.assertNotIn("cache_write_1h", current["gpt-6.1-terra"])
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            before = path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino
            unchanged = refresh(path, str(SOURCE))
            self.assertFalse(unchanged.changed)
            self.assertEqual(unchanged.updated, report.updated)
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino), before)
            with self.assertRaises(PricingError):
                refresh(path, str(path.parent / "missing"))
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino), before)

    def test_concurrent_refresh_is_refused(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch

        from sandboxapi.pricing import PricingBusy

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.json"
            path.write_text("{}")
            started, finish = threading.Event(), threading.Event()

            def delayed_source(source):
                if source == str(SOURCE):
                    started.set()
                    if not finish.wait(5):
                        raise RuntimeError("test did not release the refresh")
                return read_source(source)

            with patch("sandboxapi.pricing.read_source", side_effect=delayed_source), ThreadPoolExecutor() as pool:
                work = pool.submit(refresh, path, str(SOURCE))
                try:
                    self.assertTrue(started.wait(5))
                    with self.assertRaises(PricingBusy):
                        refresh(path, str(SOURCE))
                    self.assertEqual(path.read_text(), "{}")
                finally:
                    finish.set()
                self.assertTrue(work.result().changed)
