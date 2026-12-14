"""The request recorder's listener."""

from __future__ import annotations

import socket
import sys
import threading

from ..pcctl_api import redactor
from .authority import ensure_authority
from .configuration import Config
from .records import Journal, readable_codings
from .relay import Trace, serve_client


def say(message: str) -> None:
    """Print one line to the service's log.

    Args:
        message: The sentence.
    """
    print(f"httptrace: {message}", flush=True)


def guarded(state: Trace, client: socket.socket, peer_port: int) -> None:
    """Serve one client and keep whatever goes wrong inside its connection.

    Args:
        state: The recorder's state.
        client: The client's socket.
        peer_port: The port it connected from.
    """
    try:
        serve_client(state, client, peer_port)
    except Exception as error:
        # one connection that fails must not end the recorder every other program talks through
        say(f"connection from port {peer_port}: {type(error).__name__}: {error}")


def serve(config: Config) -> None:
    """Accept clients forever, one thread each.

    Args:
        config: The program's configuration.
    """
    redact = redactor(config.pcctl_root)
    state = Trace(config, ensure_authority(config.folder), Journal(config.out), readable_codings(), redact)
    with socket.create_server(config.listen, backlog=128, reuse_port=False) as listener:
        say(f"recording to {config.out}, listening on {config.listen[0]}:{config.listen[1]}")
        while True:
            try:
                client, peer = listener.accept()
            except OSError as error:
                say(f"accept failed: {error}")
                continue
            threading.Thread(target=guarded, args=(state, client, peer[1]), daemon=True).start()


def main() -> int:
    """Run the command."""
    try:
        serve(Config.from_env())
    except (OSError, RuntimeError) as error:
        print(f"sandbox-httptrace: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0
