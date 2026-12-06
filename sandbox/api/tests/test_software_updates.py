"""Read the published versions and compare them with the sandbox's, without network."""

import unittest

import httpx

from sandboxapi.software_updates import Upstream, fetch, newer, updates_document
from sandboxapi.software_updates.advice import newest_image
from sandboxapi.software_updates.upstream import reason


class UpstreamTest(unittest.TestCase):
    """Each source answers or becomes an error line."""

    def test_fetch_reads_each_source(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "api.github.com" in url:
                return httpx.Response(200, json={"tag_name": "rust-v0.175.0"})
            if url.endswith("/stable"):
                return httpx.Response(200, text="2.1.332\n")
            if url.endswith("/latest"):
                return httpx.Response(200, text="<html>")
            if "hub.docker.com/v2/repositories/owner/agent-sandbox/" in url:
                return httpx.Response(200, json={"results": [{"name": "1.9.0-cpu"}, {"name": "cpu"}]})
            return httpx.Response(404)

        found = fetch(httpx.Client(transport=httpx.MockTransport(answer)), "owner/agent-sandbox:1.8.0-cpu")
        self.assertEqual(found, Upstream("2.1.332", None, "0.175.0", ("1.9.0-cpu", "cpu")))
        self.assertEqual(
            reason(httpx.HTTPStatusError("x", request=httpx.Request("GET", "https://a"), response=httpx.Response(503))),
            "it answered 503",
        )

    def test_a_source_that_fails_is_an_error_not_a_failure(self) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        found = fetch(httpx.Client(transport=httpx.MockTransport(refuse)), None)
        self.assertEqual((found.claude_stable, found.codex, found.image_tags), (None, None, ()))
        self.assertEqual(len(found.errors), 3)


class AdviceTest(unittest.TestCase):
    """Versions compare numerically and every update becomes one suggestion."""

    def test_versions_compare_as_numbers(self) -> None:
        self.assertTrue(newer("2.1.40", "2.1.4"))
        self.assertFalse(newer("2.1.4", "2.1.40"))
        self.assertFalse(newer(None, "1.0.0"))
        self.assertFalse(newer("1.0.0", None))

    def test_the_newest_image_keeps_the_variant(self) -> None:
        tags = ("1.10.0-cuda", "1.9.0-cpu", "1.9.0-cpu-headless", "cpu", "1.7.0-cpu")
        self.assertEqual(newest_image("owner/agent-sandbox:1.8.0-cpu", tags), "1.9.0-cpu")
        self.assertEqual(newest_image("owner/agent-sandbox:1.8.0-cpu-headless", tags), "1.9.0-cpu-headless")
        self.assertIsNone(newest_image("owner/agent-sandbox:1.9.0-cpu", tags))
        self.assertIsNone(newest_image("agent-sandbox-local", tags))

    def test_nothing_to_do_and_no_report(self) -> None:
        upstream = Upstream("2.1.300", "2.1.300", "0.174.0")
        document = updates_document(None, {}, upstream, {}, "2026-12-06T00:00:00+00:00")
        self.assertEqual(document["suggestions"], [])
        self.assertEqual(len(document["errors"]), 1)

    def test_claude_models_offered_are_suggested_until_dismissed(self) -> None:
        offered = [{"model": "claude-big[1m]", "label": "Big", "description": "Most capable"}]
        report = {"agents": {"claude": {"version": "2.1.300", "model": "claude-opus-5-5", "models": offered}}}
        upstream = Upstream("2.1.300", "2.1.300", None)
        suggested = updates_document(report, {}, upstream, {}, "")["suggestions"]
        self.assertEqual([(item["agent"], item["model"]) for item in suggested], [("claude", "claude-big[1m]")])
        self.assertIn("Most capable", suggested[0]["detail"])
        dismissed = updates_document(report, {}, upstream, {"claude": ["claude-big[1m]"]}, "")["suggestions"]
        self.assertEqual(dismissed, [])


if __name__ == "__main__":
    unittest.main()
