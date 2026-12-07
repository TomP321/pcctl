"""Read the published versions and compare them with the sandbox's, without network."""

import unittest

import httpx

from sandboxapi.software_updates import Upstream, fetch, newer, updates_document
from sandboxapi.software_updates.advice import newest_image, newest_in_major
from sandboxapi.software_updates.upstream import reason, stable_versions

OPENCODE_RELEASES = [
    {"tag_name": "v2.5.0-beta.1", "prerelease": True, "draft": False},
    {"tag_name": "v2.4.5", "prerelease": False, "draft": False},
    {"tag_name": "v1.19.6", "prerelease": False, "draft": False},
    {"tag_name": "process-daemon-v0.6.0", "prerelease": False, "draft": False},
    {"tag_name": "v2.6.0", "prerelease": True, "draft": False},
    {"tag_name": "v2.7.0", "prerelease": False, "draft": True},
    {"tag_name": "v2.4.10", "prerelease": False, "draft": False},
    {"tag_name": "pr-100-screenshots", "prerelease": True, "draft": False},
    {"name": "no tag"},
    "not a release",
]


class UpstreamTest(unittest.TestCase):
    """Each source answers or becomes an error line."""

    def test_fetch_reads_each_source(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/sst/opencode/releases?per_page=100":
                return httpx.Response(200, json=OPENCODE_RELEASES)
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
        published = ("2.4.5", "1.19.6", "2.4.10")
        self.assertEqual(found, Upstream("2.1.332", None, "0.175.0", ("1.9.0-cpu", "cpu"), opencode=published))
        self.assertEqual(
            reason(httpx.HTTPStatusError("x", request=httpx.Request("GET", "https://a"), response=httpx.Response(503))),
            "it answered 503",
        )

    def test_a_source_that_fails_is_an_error_not_a_failure(self) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        found = fetch(httpx.Client(transport=httpx.MockTransport(refuse)), None)
        self.assertEqual((found.claude_stable, found.codex, found.image_tags, found.opencode), (None, None, (), ()))
        self.assertEqual(len(found.errors), 4)
        self.assertEqual(found.errors[-1], "OpenCode's GitHub releases did not answer: ConnectError.")

    def test_opencode_releases_that_are_not_a_list_are_an_error(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"message": "Moved Permanently"})

        found = fetch(httpx.Client(transport=httpx.MockTransport(answer)), None)
        self.assertEqual(found.opencode, ())
        self.assertIn("OpenCode's GitHub releases did not answer: ValueError.", found.errors)
        with self.assertRaises(ValueError):
            stable_versions(None)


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

    def test_opencode_is_compared_within_its_major_version(self) -> None:
        published = ("3.0.1", "2.4.5", "1.19.6", "2.4.10")
        self.assertEqual(newest_in_major(published, "2.4.5"), "2.4.10")
        self.assertEqual(newest_in_major(published, "1.19.6"), "1.19.6")
        self.assertEqual(newest_in_major(published, None), "3.0.1")
        self.assertIsNone(newest_in_major(published, "4.0.0"))
        self.assertIsNone(newest_in_major((), "2.4.5"))
        models = [{"model": "fixture-other", "label": None, "description": None}]
        opencode = {"version": "2.4.5", "model": "fixture-model", "models": models}
        upstream = Upstream("2.1.300", "2.1.300", "0.174.0", opencode=published)
        document = updates_document({"agents": {"opencode": opencode}}, {"folder": "/srv/sandbox"}, upstream, {}, "")
        self.assertEqual(
            document["software"][-1], {"name": "OpenCode", "installed": "2.4.5", "available": "2.4.10", "update": True}
        )
        self.assertEqual(
            [(item["kind"], item["agent"], item["title"]) for item in document["suggestions"]],
            [("agent", "opencode", "OpenCode 2.4.10 is out")],
        )
        self.assertEqual(document["suggestions"][0]["command"], "cd /srv/sandbox && python3 sandboxctl build")
        current = updates_document({"agents": {"opencode": {**opencode, "version": "2.4.10"}}}, {}, upstream, {}, "")
        self.assertEqual(current["suggestions"], [])
        without = updates_document({"agents": {}}, {}, upstream, {}, "")
        self.assertEqual(
            without["software"][-1], {"name": "OpenCode", "installed": None, "available": "3.0.1", "update": False}
        )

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
