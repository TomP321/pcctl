"""The HTTP API."""

import hmac
import json
import sys
import time
from http.server import BaseHTTPRequestHandler

from .account_limits import refresh_limits
from .account_logins import cancel_login, login_view, send_input, start_login
from .account_logout import log_out
from .account_status import account_status
from .containers import workers
from .context import Launcher, control_token, token
from .session_stop import stop_session
from .workers import end_session, run_turn, start_session, task_status

CONTROL_ROUTES = ("/accounts/", "/sessions/")


def make_handler(launcher: Launcher) -> type[BaseHTTPRequestHandler]:
    """Build the HTTP request handler."""

    class Handler(BaseHTTPRequestHandler):
        """Request handler for this process."""

        protocol_version = "HTTP/1.1"
        server_version = "sandbox-launcher"

        def log_message(self, fmt: str, *args: object) -> None:
            """Log the HTTP request."""
            if self.command == "GET" and args[1:2] == ("200",):
                return  # the gateway asks about a running task every second
            sys.stderr.write(f"{time.strftime('%H:%M:%S')} {fmt % args}\n")

        def answer(self, code: int, doc: object) -> None:
            """Send an HTTP response."""
            body = json.dumps(doc).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, want: str | None = None) -> bool:
            """Check request authorization.

            Args:
                want: The token expected; the task token when None.

            Returns:
                Whether the request may go on; a 401 has been answered otherwise.
            """
            want = token(launcher) if want is None else want
            auth = self.headers.get("Authorization") or ""
            given = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
            if len(want) >= 16 and given and hmac.compare_digest(want.encode(), given.encode()):
                return True
            self.answer(401, {"error": "unauthorized"})
            return False

        def document(self) -> object:
            """Read the request's JSON body."""
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(min(length, 65536)) or b"{}")

        def control(self, method: str) -> None:
            """Serve the backend's routes, open to the control token only.

            Args:
                method: GET, POST or DELETE.
            """
            if not self.allowed(control_token(launcher)):
                return None
            try:
                if self.path.startswith("/sessions/"):
                    if method != "POST" or self.path != "/sessions/stop":
                        return self.answer(404, {"error": "not found"})
                    doc = self.document()
                    return self.answer(
                        200, stop_session(launcher, doc.get("session") if isinstance(doc, dict) else None)
                    )
                parts = self.path.split("/")[2:]
                if method == "GET" and parts == ["status"]:
                    return self.answer(200, account_status(launcher))
                if method == "GET" and len(parts) == 2 and parts[0] == "login":
                    return self.answer(200, login_view(launcher, parts[1]))
                if method == "DELETE" and len(parts) == 2 and parts[0] == "login":
                    return self.answer(200, cancel_login(launcher, parts[1]))
                if method == "POST" and parts == ["limits"]:
                    return self.answer(200, refresh_limits(launcher))
                posted = parts == ["logout"] or (parts[:1] == ["login"] and len(parts) in (1, 3))
                if method == "POST" and posted:
                    doc = self.document()
                    if not isinstance(doc, dict):
                        raise ValueError("the body must be a JSON object")
                    if parts == ["logout"]:
                        return self.answer(200, log_out(launcher, doc.get("agent")))
                    if len(parts) == 1:
                        return self.answer(200, start_login(launcher, doc.get("agent")))
                    if parts[2] == "input":
                        return self.answer(200, send_input(launcher, parts[1], doc.get("text")))
            except LookupError as e:
                return self.answer(404, {"error": str(e)})
            except (ValueError, RuntimeError) as e:
                return self.answer(409 if isinstance(e, RuntimeError) else 400, {"error": str(e)})
            except Exception as e:
                return self.answer(500, {"error": f"{type(e).__name__}: {e}"})
            self.answer(404, {"error": "not found"})
            return None

        def do_DELETE(self) -> None:
            """Handle a DELETE request."""
            if self.path.startswith(CONTROL_ROUTES):
                return self.control("DELETE")
            if self.allowed():
                self.answer(404, {"error": "not found"})
            return None

        def do_GET(self) -> None:
            """Handle a GET request."""
            if self.path == "/healthz":
                return self.answer(200, {"ok": True})
            if self.path.startswith(CONTROL_ROUTES):
                return self.control("GET")
            if not self.allowed():
                return None
            try:
                if self.path.startswith("/task/"):
                    return self.answer(200, task_status(launcher, self.path[6:]))
                if self.path == "/workers":
                    return self.answer(
                        200,
                        {
                            t: {"state": c.state, "status": c.status, "name": c.name}
                            for t, c in workers(launcher).items()
                        },
                    )
            except ValueError as e:
                return self.answer(400, {"error": str(e)})
            except Exception as e:
                return self.answer(500, {"error": f"{type(e).__name__}: {e}"})
            self.answer(404, {"error": "not found"})
            return None

        def do_POST(self) -> None:
            """Handle a POST request."""
            if self.path.startswith(CONTROL_ROUTES):
                return self.control("POST")
            if not self.allowed():
                return None
            try:
                length = int(self.headers.get("Content-Length") or 0)
                doc = json.loads(self.rfile.read(min(length, 65536)) or b"{}")
                if self.path == "/turn":
                    return self.answer(200, run_turn(launcher, doc.get("task"), doc.get("turn"), doc.get("session")))
                if self.path == "/session":
                    return self.answer(200, start_session(launcher, doc.get("session")))
                if self.path == "/session/end":
                    return self.answer(200, end_session(launcher, doc.get("session")))
            except (ValueError, RuntimeError) as e:
                return self.answer(409 if isinstance(e, RuntimeError) else 400, {"error": str(e)})
            except Exception as e:
                return self.answer(500, {"error": f"{type(e).__name__}: {e}"})
            self.answer(404, {"error": "not found"})
            return None

    return Handler
