"""Tests of the request recorder and of the monitor's request log."""

import base64
import gzip
import http.server
import json
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sandbox/image/lib"))

from sandboxd.httptrace import authority as authority_module
from sandboxd.httptrace import relay
from sandboxd.httptrace.configuration import Config, enabled, listen_address
from sandboxd.httptrace.exchanges import Mode, Tap, client_bytes, close, server_bytes
from sandboxd.httptrace.framing import Body, Framing, framing_of, take_body
from sandboxd.httptrace.heads import read_request, read_response, rewritten_request
from sandboxd.httptrace.hello import read_hello
from sandboxd.httptrace.masking import masked, masked_target, masked_text
from sandboxd.httptrace.records import Client, Journal, Target, body_view, exchange_line, readable_codings
from sandboxd.httptrace.service import guarded

READABLE = frozenset(("gzip", "deflate", "identity"))


def tap_with(limit=1024, origin_form=False):
    finished = []
    return Tap(limit, origin_form, READABLE, lambda exchange, ended: finished.append(exchange)), finished


class HeadsTest(unittest.TestCase):
    def test_a_request_head_is_parsed_and_only_its_codings_and_proxy_headers_change(self):
        raw = (
            b"GET http://example.test:8080/a?b=1 HTTP/1.1\r\nHost: example.test:8080\r\n"
            b"Accept-Encoding: br, gzip;q=0.8, zstd\r\nProxy-Connection: Keep-Alive\r\nX-Odd:  kept as is \r\n\r\n"
        )
        head = read_request(raw)
        self.assertEqual((head.method, head.target), ("GET", "http://example.test:8080/a?b=1"))
        self.assertEqual(head.headers[1], ("accept-encoding", "br, gzip;q=0.8, zstd"))
        sent = rewritten_request(raw, origin_form=True, readable=READABLE)
        expected = (
            b"GET /a?b=1 HTTP/1.1\r\nHost: example.test:8080\r\nAccept-Encoding: gzip;q=0.8\r\n"
            b"X-Odd:  kept as is \r\nConnection: close\r\n\r\n"
        )
        self.assertEqual(sent, expected)
        kept = rewritten_request(
            b"GET /x HTTP/1.1\r\nAccept-Encoding: br\r\n\r\n", origin_form=False, readable=READABLE
        )
        self.assertEqual(kept, b"GET /x HTTP/1.1\r\nAccept-Encoding: identity\r\n\r\n")
        self.assertEqual(read_response(b"HTTP/1.1 404 Not Found\r\nA: b\r\n\r\n").status, 404)
        for bad in (b"PRI * HTTP/2.0\r\n\r\n", b"GET /x HTTP/1.1\r\nno colon\r\n\r\n"):
            with self.assertRaises(ValueError):
                read_request(bad)

    def test_a_body_ends_by_its_length_its_chunks_or_the_connection(self):
        self.assertEqual(framing_of([("content-length", "5")], response=False), (Framing.LENGTH, 5))
        self.assertEqual(framing_of([("transfer-encoding", "gzip, chunked")], response=True), (Framing.CHUNKED, 0))
        self.assertEqual(framing_of([], response=True), (Framing.CLOSE, 0))
        self.assertEqual(framing_of([], response=False), (Framing.NONE, 0))
        body = Body(Framing.CHUNKED, limit=4)
        stream = b"3\r\nabc\r\n4;ext=1\r\ndefg\r\n0\r\nTrailer: x\r\n\r\nNEXT"
        used = sum(take_body(body, stream[index : index + 1]) for index in range(len(stream) - 4))
        self.assertEqual((used, body.done, body.size, bytes(body.kept)), (len(stream) - 4, True, 7, b"abcd"))
        whole = Body(Framing.CHUNKED, limit=10)
        self.assertEqual(take_body(whole, stream), len(stream) - 4)
        with self.assertRaises(ValueError):
            take_body(Body(Framing.CHUNKED, limit=1), b"zz\r\n")

    def test_a_client_hello_gives_the_name_and_protocols_and_other_bytes_are_not_tls(self):
        context = ssl.create_default_context()
        context.set_alpn_protocols(["h2", "http/1.1"])
        outgoing = ssl.MemoryBIO()
        tls = context.wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname="api.example.test")
        with self.assertRaises(ssl.SSLWantReadError):
            tls.do_handshake()
        first = outgoing.read()
        hello = read_hello(first)
        self.assertEqual((hello.tls, hello.name, hello.protocols), (True, "api.example.test", ("h2", "http/1.1")))
        self.assertIsNone(read_hello(first[:40]))
        self.assertIsNone(read_hello(b"SSH"))
        self.assertFalse(read_hello(b"SSH-2.0-OpenSSH_9.6\r\n").tls)


class TapTest(unittest.TestCase):
    def test_exchanges_are_paired_in_order_and_bodies_kept_up_to_the_limit(self):
        tap, finished = tap_with(limit=4)
        first = b"POST /a HTTP/1.1\r\nHost: h\r\nContent-Length: 6\r\n\r\nabcdef"
        second = b"HEAD /b HTTP/1.1\r\nHost: h\r\n\r\n"
        sent = b"".join(
            client_bytes(tap, (first + second)[index : index + 7]) for index in range(0, len(first + second), 7)
        )
        self.assertEqual(sent, first + second)
        answer = (
            b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nhi\r\n0\r\n\r\n"
            b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n"
        )
        for index in range(0, len(answer), 5):
            self.assertEqual(server_bytes(tap, answer[index : index + 5]), b"")
        self.assertEqual([(e.method, e.target, e.status) for e in finished], [("POST", "/a", 200), ("HEAD", "/b", 200)])
        self.assertEqual((finished[0].request_body.size, bytes(finished[0].request_body.kept)), (6, b"abcd"))
        self.assertEqual(bytes(finished[0].response_body.kept), b"hi")
        self.assertIsNone(finished[1].response_body)

    def test_a_response_to_the_end_of_the_connection_and_requests_left_without_one(self):
        tap, finished = tap_with()
        client_bytes(tap, b"GET /stream HTTP/1.1\r\nHost: h\r\n\r\nGET /late HTTP/1.1\r\nHost: h\r\n\r\n")
        server_bytes(tap, b"HTTP/1.0 200 OK\r\n\r\npart one, ")
        server_bytes(tap, b"part two")
        self.assertEqual(finished, [])
        close(tap)
        self.assertEqual([(e.target, e.status, e.error) for e in finished][0], ("/stream", 200, None))
        self.assertEqual(bytes(finished[0].response_body.kept), b"part one, part two")
        self.assertEqual((finished[1].status, finished[1].error), (None, "the connection closed before a response"))
        close(tap)
        self.assertEqual(len(finished), 2)

    def test_an_upgrade_is_counted_and_what_is_not_http_goes_by_untouched(self):
        tap, finished = tap_with()
        client_bytes(tap, b"GET /socket HTTP/1.1\r\nHost: h\r\nUpgrade: websocket\r\n\r\n")
        server_bytes(tap, b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n\x81\x02hi")
        self.assertEqual(client_bytes(tap, b"\x81\x85frame"), b"\x81\x85frame")
        close(tap)
        self.assertEqual((finished[0].upgraded, finished[0].sent, finished[0].received), ("websocket", 7, 4))
        other, others = tap_with()
        self.assertEqual(client_bytes(other, b"\x00\x01binary protocol"), b"\x00\x01binary protocol")
        self.assertIs(other.mode, Mode.DEAD)
        self.assertEqual(client_bytes(other, b"more"), b"more")
        held, unused_finished = tap_with()
        self.assertEqual(client_bytes(held, b"GET /x HT"), b"")
        self.assertEqual(client_bytes(held, b"TP/1.1\r\n\r\n"), b"GET /x HTTP/1.1\r\n\r\n")
        self.assertEqual(server_bytes(held, b"garbage\r\n\r\n"), b"")
        self.assertIs(held.mode, Mode.DEAD)
        close(held)
        self.assertEqual(others, [])


class RecordsTest(unittest.TestCase):
    def test_secret_headers_are_masked_and_cookie_names_kept(self):
        self.assertEqual(masked("authorization", "Bearer abcdef"), "Bearer [masked, 6 characters]")
        self.assertEqual(masked("x-api-key", "sk-12345"), "[masked, 8 characters]")
        self.assertEqual(masked("cookie", "sid=abc; theme=dark"), "sid=[masked]; theme=[masked]")
        self.assertEqual(masked("set-cookie", "sid=abc; Path=/; HttpOnly"), "sid=[masked]; Path=/; HttpOnly")
        self.assertEqual(masked("accept", "*/*"), "*/*")

    def test_the_credentials_of_a_body_and_of_an_address_are_masked(self):
        answer = '{"access_token": "abc\\"def", "expires_in": 3600, "refresh_token":"clipped before its en'
        expected = (
            '{"access_token": "[masked, 8 characters]", "expires_in": 3600, "refresh_token":"[masked, 21 characters]'
        )
        self.assertEqual(masked_text(answer, "application/json"), expected)
        self.assertEqual(
            masked_text('data: {"Token":"t"}', "text/event-stream"), 'data: {"Token":"[masked, 1 characters]"}'
        )
        echoed = '{"data": "{\\"password\\": \\"hunter2\\"}", "headers": {"Authorization": "Bearer abc"}}'
        nested = '{"data": "{\\"password\\": \\"[masked, 7 characters]\\"}", '
        self.assertEqual(
            masked_text(echoed, "application/json"), nested + '"headers": {"Authorization": "[masked, 10 characters]"}}'
        )
        form = "grant_type=refresh_token&refresh_token=abcdef&client_id=public"
        masked_form = "grant_type=refresh_token&refresh_token=[masked, 6 characters]&client_id=public"
        self.assertEqual(masked_text(form, "application/x-www-form-urlencoded"), masked_form)
        self.assertEqual(masked_text("monkey=1&key=2", "application/x-www-form-urlencoded"), "monkey=1&key=2")
        self.assertEqual(
            masked_target("/v1/country?key=7e40&monkey=1"), "/v1/country?key=[masked, 4 characters]&monkey=1"
        )
        self.assertEqual(masked_target("/token/password=1"), "/token/password=1")
        body = Body(Framing.LENGTH, limit=64, size=22, kept=bytearray(b'{"password": "hunter2"}'))
        view = body_view(body, [("content-type", "application/json")])
        self.assertEqual(view["text"], '{"password": "[masked, 7 characters]"}')

    def test_a_body_is_decoded_shown_as_text_or_base64_and_marked_when_clipped(self):
        packed = gzip.compress(('{"a": "' + "".join(str(number) for number in range(3000)) + '"}').encode())
        body = Body(Framing.LENGTH, limit=64, size=len(packed), kept=bytearray(packed[:64]))
        view = body_view(body, [("content-encoding", "gzip"), ("content-type", "application/json")])
        self.assertEqual((view["size"], view["clipped"], view["text"][:8]), (len(packed), True, '{"a": "0'))
        image = Body(Framing.LENGTH, limit=64, size=4, kept=bytearray(b"\x89PNG"))
        self.assertEqual(body_view(image, [("content-type", "image/png")]), {"size": 4, "base64": "iVBORw=="})
        packed_other = Body(Framing.LENGTH, limit=64, size=3, kept=bytearray(b"\x0b\x00\x80"))
        view = body_view(packed_other, [("content-encoding", "br"), ("content-type", "text/html")])
        self.assertEqual(view, {"size": 3, "coding": "br", "base64": base64.b64encode(b"\x0b\x00\x80").decode()})
        self.assertEqual(body_view(None, []), {"size": 0})
        self.assertIn("gzip", readable_codings())

    def test_settings_come_from_the_environment(self):
        self.assertTrue(enabled({}))
        self.assertFalse(enabled({"SANDBOX_HTTP_TRACE": "off"}))
        self.assertEqual(listen_address({"SANDBOX_HTTP_TRACE_LISTEN": "0.0.0.0:9000"}), ("0.0.0.0", 9000))
        env = {"SANDBOX_HTTP_TRACE_BODY_KB": "2", "SANDBOX_HTTP_TRACE_PASS": "*.pinned.test, other.test"}
        config = Config.from_env(env)
        self.assertEqual((config.listen, config.body_limit), (("127.0.0.1", 8790), 2048))
        self.assertEqual(config.passed, ("pinned.test", "other.test"))
        self.assertEqual(Config.from_env({"SANDBOX_HTTP_TRACE_BODY_KB": "many"}).body_limit, 32 * 1024)


class Echo(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        sent = self.rfile.read(int(self.headers["Content-Length"]))
        body = gzip.compress(
            json.dumps({"path": self.path, "sent": sent.decode(), "coding": self.headers["Accept-Encoding"]}).encode()
        )
        self.send_response(200)
        for name, value in (("Content-Type", "application/json"), ("Content-Encoding", "gzip")):
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(shutil.which("openssl"), "needs the openssl command")
class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.authority = authority_module.ensure_authority(self.tmp / "authority")
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.listener.close)
        config = Config(
            self.listener.getsockname(), self.tmp, self.tmp / "http.jsonl", 4096, ("passed.test",), "/nowhere"
        )
        self.state = relay.Trace(config, self.authority, Journal(config.out), READABLE, str)
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                client, peer = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=guarded, args=(self.state, client, peer[1]), daemon=True).start()

    def server(self, secure):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        if secure:
            server.socket = authority_module.server_context(self.authority, "localhost").wrap_socket(
                server.socket, server_side=True
            )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def lines(self, count):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                found = [json.loads(line) for line in self.state.journal.path.read_text().splitlines()]
            except OSError:
                found = []
            if len(found) >= count:
                return found
            time.sleep(0.02)
        self.fail(f"fewer than {count} lines were written")

    def opener(self, context=None):
        address = "http://127.0.0.1:%d" % self.listener.getsockname()[1]
        handlers = [urllib.request.ProxyHandler({"http": address, "https": address})]
        if context is not None:
            handlers.append(urllib.request.HTTPSHandler(context=context))
        return urllib.request.build_opener(*handlers)

    def test_a_clear_request_is_read_and_its_gzip_body_decoded(self):
        port = self.server(secure=False)
        request = urllib.request.Request(f"http://127.0.0.1:{port}/items?n=1", data=b'{"x": 1}', method="POST")
        request.add_header("Authorization", "Bearer fixture-secret")
        request.add_header("Accept-Encoding", "br, gzip")
        answer = json.loads(gzip.decompress(self.opener().open(request, timeout=5).read()))
        self.assertEqual(answer, {"path": "/items?n=1", "sent": '{"x": 1}', "coding": "gzip"})
        line = self.lines(1)[0]
        expected = {
            "kind": "http",
            "method": "POST",
            "scheme": "http",
            "host": "127.0.0.1",
            "port": port,
            "status": 200,
        }
        self.assertEqual({name: line[name] for name in expected}, expected)
        self.assertEqual(line["path"], "/items?n=1")
        self.assertEqual(line["request"]["text"], '{"x": 1}')
        self.assertIn(["authorization", "Bearer [masked, 14 characters]"], line["request"]["headers"])
        self.assertEqual(json.loads(line["response"]["text"])["sent"], '{"x": 1}')
        self.assertNotIn("pid", line)

    def test_the_program_behind_a_connection_is_found_by_its_socket(self):
        import subprocess

        from sandboxd.httptrace.clients import client_program

        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]
        script = f"import socket, sys; s = socket.create_connection(('127.0.0.1', {port})); sys.stdin.read()"
        child = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdin.close)
        accepted, peer = listener.accept()
        self.addCleanup(accepted.close)
        found = client_program(peer[1], port)
        self.assertEqual((found.pid, found.program), (child.pid, Path(sys.executable).resolve().name))
        self.assertIn("socket.create_connection", found.command)
        self.assertEqual(client_program(1, port), Client())

    def test_tls_is_read_through_the_authority_and_left_alone_where_it_cannot_be(self):
        port = self.server(secure=True)
        trusting = ssl.create_default_context(cafile=str(self.authority.certificate))
        with patch.object(
            relay.ssl,
            "create_default_context",
            return_value=ssl.create_default_context(cafile=str(self.authority.certificate)),
        ):
            request = urllib.request.Request(f"https://localhost:{port}/secure", data=b"ping", method="POST")
            answer = json.loads(gzip.decompress(self.opener(trusting).open(request, timeout=5).read()))
        self.assertEqual(answer["sent"], "ping")
        line = self.lines(1)[0]
        self.assertEqual(
            (line["kind"], line["scheme"], line["host"], line["path"], line["status"]),
            ("http", "https", "localhost", "/secure", 200),
        )
        request = urllib.request.Request(f"https://localhost:{port}/unchecked", data=b"ping", method="POST")
        answer = json.loads(gzip.decompress(self.opener(trusting).open(request, timeout=5).read()))
        self.assertEqual(answer["path"], "/unchecked")
        tunnel = self.lines(2)[1]
        self.assertEqual((tunnel["kind"], tunnel["host"], tunnel["port"]), ("tunnel", "localhost", port))
        self.assertIn("the server's TLS could not be checked", tunnel["reason"])
        self.assertGreater(tunnel["received"], 0)

    def test_an_unreachable_server_and_a_passed_host_are_written_down(self):
        closed = socket.create_server(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()
        with self.assertRaises(OSError):
            self.opener().open(f"https://127.0.0.1:{port}/", timeout=5)
        line = self.lines(1)[0]
        self.assertEqual((line["kind"], line["port"]), ("tunnel", port))
        self.assertIn("the server was not reached", line["error"])
        self.assertEqual(relay.passes(self.state, "api.passed.test"), "the host is in SANDBOX_HTTP_TRACE_PASS")
        self.assertIsNone(relay.passes(self.state, "notpassed.test"))
        self.state.refused["pinned.test"] = time.monotonic()
        self.assertIn("refused the recorder's certificate", relay.passes(self.state, "pinned.test"))
        self.state.refused["pinned.test"] -= relay.REFUSED_FOR_S + 1
        self.assertIsNone(relay.passes(self.state, "pinned.test"))

    def test_the_line_of_an_exchange_names_its_target_and_program(self):
        tap, finished = tap_with()
        client_bytes(tap, b"GET http://h.test/a HTTP/1.1\r\nHost: h.test\r\n\r\n")
        server_bytes(tap, b"HTTP/1.1 204 No Content\r\n\r\n")
        line = exchange_line(
            finished[0],
            finished[0].started + 0.25,
            Target("http", "h.test", 80),
            Client(7, "curl", 'curl -d {"token": "abc"} h.test'),
        )
        self.assertEqual(
            (line["ms"], line["path"], line["status"], line["program"], line["command"]),
            (250, "/a", 204, "curl", 'curl -d {"token": "[masked, 3 characters]"} h.test'),
        )
        self.assertEqual(line["response"], {"headers": [], "size": 0})


class MonitorRequestsTest(unittest.TestCase):
    def setUp(self):
        from sandboxd.monitor.configuration import Config as MonitorConfig
        from sandboxd.monitor.context import Monitor

        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.worker = "s-cc136373-d463-4ebf-b05a-0d1426fce718"
        self.now = time.time()
        day = time.strftime("http-%Y%m%d.jsonl", time.localtime(self.now))
        request = {"headers": [["host", "api.example.test"]], "size": 12, "text": "hello server"}
        first = {"t": self.now - 60, "ms": 40, "kind": "http", "method": "POST", "scheme": "https"}
        first.update(host="api.example.test", port=443, path="/v1/items", status=201, program="curl", pid=7)
        first.update(request=request, response={"headers": [], "size": 0})
        tunnel = {"t": self.now - 30, "ms": 900, "kind": "tunnel", "host": "pinned.example.test", "port": 443}
        tunnel.update(sent=700, received=5000, reason="the client speaks only h2")
        for folder, lines in (
            (self.tmp / "store/http", [first, "not json", {"no": "time"}]),
            (self.tmp / "store/workers" / self.worker / "http", [tunnel]),
        ):
            folder.mkdir(parents=True)
            text = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)
            (folder / day).write_text(text)
        env = {"SANDBOX_MONITOR_SOURCE": str(self.tmp / "home"), "SANDBOX_MONITOR_STORE": str(self.tmp / "store")}
        self.monitor = Monitor(MonitorConfig.from_env({**env, "PCCTL_ROOT": str(ROOT)}))

    def rows(self, since=None, grep="", machine=None, limit=100):
        from sandboxd.monitor.request_log import request_rows
        from sandboxd.monitor.request_scopes import all_scopes

        return request_rows(all_scopes(self.monitor, since, None, machine), grep, limit)

    def test_requests_of_every_container_are_listed_filtered_and_read_back(self):
        from sandboxd.monitor.request_log import request_detail, requests_text

        rows = self.rows(self.now - 3600)
        found = [(row["machine"], row["kind"], row["host"]) for row in rows]
        self.assertEqual(found, [("main", "http", "api.example.test"), (self.worker, "tunnel", "pinned.example.test")])
        self.assertEqual((rows[0]["request_size"], rows[0]["response_size"], rows[0]["status"]), (12, 0, 201))
        self.assertNotIn("request", rows[0])
        self.assertEqual((rows[1]["reason"], rows[1]["received"]), ("the client speaks only h2", 5000))
        self.assertEqual(len(self.rows(self.now - 3600, grep="v1/items 201")), 1)
        self.assertEqual(len(self.rows(self.now - 3600, machine=self.worker)), 1)
        self.assertEqual(self.rows(self.now - 10), [])
        self.assertEqual([row["kind"] for row in self.rows(limit=1)], ["tunnel"])
        detail = request_detail(self.monitor, rows[0]["id"])
        self.assertEqual((detail["machine"], detail["request"]["text"]), ("main", "hello server"))
        other = "1" if rows[0]["id"].endswith("0") else "0"
        self.assertIsNone(request_detail(self.monitor, rows[0]["id"][:-1] + other))
        self.assertIsNone(request_detail(self.monitor, "main~not-a-time~00000000"))
        text = requests_text(rows)
        self.assertIn("curl  POST https://api.example.test/v1/items  201  40 ms", text)
        self.assertIn(f"{self.worker}  ?  TUNNEL pinned.example.test:443  (the client speaks only h2)", text)
        self.assertEqual(requests_text([]), "No requests recorded match these filters.\n")

    def test_a_session_is_its_own_container_or_the_sandbox_while_it_ran(self):
        from sandboxd.monitor.request_log import request_rows
        from sandboxd.monitor.request_scopes import session_scopes

        sessions = self.tmp / "store/sessions"
        own = sessions / self.worker.removeprefix("s-")
        shared = sessions / "99999999-aaaa-4bbb-8ccc-dddddddddddd"
        for folder, started, last in ((own, self.now - 100, self.now - 5), (shared, self.now - 70, self.now - 50)):
            folder.mkdir(parents=True)
            record = {"id": folder.name, "started": started, "last": last, "ended": last}
            (folder / "session.json").write_text(json.dumps(record))
        scopes = session_scopes(self.monitor, own, None, None)
        self.assertEqual([(scope.machine, scope.since) for scope in scopes], [(self.worker, None)])
        self.assertEqual([row["host"] for row in request_rows(scopes, "", 100)], ["pinned.example.test"])
        scopes = session_scopes(self.monitor, shared, None, None)
        self.assertEqual([scope.machine for scope in scopes], ["main"])
        self.assertEqual((round(self.now - scopes[0].since), round(self.now - scopes[0].until)), (72, 48))
        self.assertEqual([row["host"] for row in request_rows(scopes, "", 100)], ["api.example.test"])
        self.assertEqual(request_rows(session_scopes(self.monitor, shared, self.now - 55, None), "", 100), [])
        with self.assertRaises(FileNotFoundError):
            session_scopes(self.monitor, sessions / "missing", None, None)

    def test_a_line_of_the_recorder_is_listed_from_its_head_and_read_back_whole(self):
        from sandboxd.httptrace.records import append
        from sandboxd.monitor import request_log

        answer = b'{"note": ",\\"request\\":{\\"size\\":77 and ,\\"response\\":{\\"size\\":88"}'
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(answer)
        tap, finished = tap_with()
        client_bytes(tap, b"POST /v1/messages?key=abc HTTP/1.1\r\nHost: h\r\nContent-Length: 5\r\n\r\nhello")
        server_bytes(tap, head + answer)
        journal = Journal(self.tmp / "http.jsonl")
        for started in (self.now - 20, self.now - 10):
            finished[0].started = started
            append(
                journal, exchange_line(finished[0], started + 1, Target("https", "h", 443), Client(7, "curl", "curl"))
            )
        day = time.strftime("http-%Y%m%d.jsonl", time.localtime(self.now))
        (self.tmp / "store/http" / day).write_bytes(journal.path.read_bytes())
        with patch.object(request_log, "BLOCK", 64):
            rows = self.rows(self.now - 25, machine="main")
            newest = self.rows(machine="main", limit=1)
            detail = request_log.request_detail(self.monitor, rows[0]["id"])
        self.assertEqual([round(self.now - row["t"]) for row in rows], [20, 10])
        self.assertEqual([round(self.now - row["t"]) for row in newest], [10])
        self.assertEqual((rows[0]["request_size"], rows[0]["response_size"]), (5, len(answer)))
        self.assertEqual((rows[0]["path"], rows[0]["program"]), ("/v1/messages?key=[masked, 3 characters]", "curl"))
        self.assertEqual((detail["request"]["text"], detail["response"]["text"]), ("hello", answer.decode()))
        self.assertEqual(list(detail)[-2:], ["request", "response"])


class SessionRoutingTest(unittest.TestCase):
    def test_only_this_machine_and_the_deployments_services_stay_off_the_recorder(self):
        from sandboxd.session.request_trace import inside_hosts

        env = {
            "PCCTL_TASK_LAUNCHER": "http://launcher:8767",
            "DOCS": "https://docs.example.test/x",
            "HOME": "/home/agent",
        }
        self.assertEqual(inside_hosts(env), ["localhost", "127.0.0.1", "::1", "launcher"])

    def test_the_session_is_left_alone_when_the_recorder_is_off_or_missing(self):
        from sandboxd.session import Config as SessionConfig
        from sandboxd.session import Session
        from sandboxd.session.request_trace import route_requests

        session = Session(SessionConfig.from_env())
        before = dict(session.session_env)
        with (
            patch.dict("os.environ", {"SANDBOX_HTTP_TRACE": "0"}),
            patch("shutil.which", return_value="/usr/local/bin/sandbox-httptrace"),
        ):
            self.assertFalse(route_requests(session))
        with patch("shutil.which", return_value=None):
            self.assertFalse(route_requests(session))
        self.assertEqual(session.session_env, before)

    def test_the_session_points_its_programs_at_the_recorder_once_its_authority_is_trusted(self):
        from sandboxd.session import Config as SessionConfig
        from sandboxd.session import Session
        from sandboxd.session import request_trace

        session = Session(SessionConfig.from_env())
        certificate = Path("/home/agent/.local/state/sandbox/httptrace/ca.pem")
        made = unittest.mock.Mock(certificate=certificate)
        which = {"sandbox-httptrace": "/usr/local/bin/sandbox-httptrace"}.get
        with (
            patch.dict("os.environ", {"PCCTL_TASK_LAUNCHER": "http://launcher:8767"}),
            patch("shutil.which", side_effect=which),
            patch.object(request_trace, "ensure_authority", return_value=made),
            patch.object(request_trace, "trust", return_value=True) as trusted,
        ):
            self.assertTrue(request_trace.route_requests(session))
        trusted.assert_called_once_with(certificate)
        env = session.session_env
        self.assertEqual(
            {env[name] for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")},
            {"http://127.0.0.1:8790"},
        )
        self.assertEqual((env["NO_PROXY"], env["no_proxy"]), ("localhost,127.0.0.1,::1,launcher",) * 2)
        self.assertEqual(
            (env["NODE_EXTRA_CA_CERTS"], env["SSL_CERT_FILE"]), (str(certificate), "/etc/ssl/certs/ca-certificates.crt")
        )
        with (
            patch("shutil.which", side_effect=which),
            patch.object(request_trace, "ensure_authority", return_value=made),
            patch.object(request_trace, "trust", return_value=False),
        ):
            untrusted = Session(SessionConfig.from_env())
            self.assertFalse(request_trace.route_requests(untrusted))
        self.assertNotIn("HTTPS_PROXY", untrusted.session_env)


if __name__ == "__main__":
    unittest.main()
