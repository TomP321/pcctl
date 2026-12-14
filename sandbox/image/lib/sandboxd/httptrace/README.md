# sandboxd httptrace

The recorder of the HTTP requests that leave a container: a proxy on the container's loopback that every
program of the session is pointed at. It writes one JSON line per request, or per connection it could not
read, to `~/.local/state/sandbox/http.jsonl`.

Started by the session supervisor as `sandbox-httptrace` (see [session](../session/README.md)), which also
trusts its certificate authority and sets the proxy variables. The monitor copies the file as its `http`
source and serves it at `/monitor/requests` (see [monitor](../monitor/README.md)). It calls the `openssl`
command for its certificates and pcctl's redactor for command lines. Standard library only.

## Modules

- `__init__`: exports the entry point and the settings.
- `configuration`: the frozen settings and the two readers the session shares (`enabled`, `listen_address`).
- `service`: the listening socket, one thread per client, and the guard that keeps a failed client from
  ending the program.
- `relay`: one client connection: a clear request, or a `CONNECT` that is decrypted or carried unread.
- `peek`: read a client's first bytes without consuming them (the request head, the TLS ClientHello).
- `hello`: the server name and the protocols a ClientHello offers.
- `authority`: the certificate authority, a certificate per host, and the TLS contexts that serve them.
- `pump`: the poll loop that carries bytes both ways between the client and the server.
- `exchanges`: the tap that follows the HTTP/1.1 exchanges in the bytes the pump carries.
- `heads`: request and response heads, and the two changes made to a request head.
- `framing`: where a body ends (length, chunks, close) and its first bytes.
- `records`: the lines, body decoding, and the file with its rotation.
- `masking`: what is hidden before a line is written.
- `clients`: the program behind a client connection.

## Settings

| Environment | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_HTTP_TRACE` | `1` | `0`, `false`, `no` or `off`: the recorder is not started and no proxy is set. |
| `SANDBOX_HTTP_TRACE_LISTEN` | `127.0.0.1:8790` | Where it listens. |
| `SANDBOX_HTTP_TRACE_BODY_KB` | `32` | KiB kept of each body; a wrong value falls back to the default. |
| `SANDBOX_HTTP_TRACE_PASS` | empty | Hosts, comma separated, never decrypted; a name covers its subdomains (`*.` is optional). |
| `PCCTL_ROOT` | `/opt/pcctl` | Where pcctl's redactor is. |

## Formats

`~/.local/state/sandbox/http.jsonl`, compact JSON, rotated at 50 MB keeping three old files. A request:

```
{"t": start, "ms": duration, "kind": "http", "method", "scheme", "host", "port", "path", "status",
 "pid", "program", "command",            when the program was found
 "upgraded", "sent", "received",         after a 101: the protocol, and the bytes each way
 "error",                                when the exchange did not end as HTTP says
 "request":  {"size", "headers": [[name, value]], "text" | "base64", "clipped", "coding"},
 "response": {"size", "headers": [[name, value]], "text" | "base64", "clipped", "coding"}}
```

`status` is null when no response came. `size` is the whole body as it crossed the wire; `text` (or `base64`
when it is not text) holds its first bytes after gzip, deflate and zstd are undone; `clipped` says bytes are
missing; `coding` names an encoding that was left as it was. `request` and `response` are the last two fields
and `size` is the first of each: the monitor lists a line from the bytes before `,"request":{"size":` without
parsing the bodies.

A connection that was not read:

```
{"t", "ms", "kind": "tunnel", "host", "port", "sent", "received", "pid", "program", "command",
 "reason" | "error"}
```

`reason` says why it was carried unread, `error` why it failed (the server was not reached, the client
refused the certificate).

## Invariants and decisions

- **An explicit proxy, not an interception.** The container has no `NET_ADMIN` and no packet filter, so
  programs reach the recorder through `HTTP_PROXY` and `HTTPS_PROXY`. A program that ignores them, or that
  is started outside the session's environment, connects directly and is not recorded. The loopback and the
  deployment's own services are in `NO_PROXY`.
- **Decrypt only what can be read and checked.** A `CONNECT` is decrypted when the first bytes are a TLS
  ClientHello offering `http/1.1`. It is carried unread, with the reason in the line, when the bytes are not
  TLS, the client offers only HTTP/2, the host is in `SANDBOX_HTTP_TRACE_PASS`, the server's certificate does
  not verify against the system's authorities, or a client refused the recorder's certificate for that host
  in the last ten minutes (a pinned certificate: the first attempt fails, the retry goes through unread).
- **HTTP/1.1 on both sides.** The recorder offers only `http/1.1` to the client and to the server; a client
  that can speak both falls back to it.
- **The bytes are relayed as they arrive.** The tap reads a copy: a streamed response reaches the client
  while it is still arriving, and what the tap cannot parse stops the tap, never the connection. Only request
  heads are held until complete, because two things change in them: codings the recorder cannot undo (`br`)
  leave `Accept-Encoding`, and a clear request to the proxy becomes origin-form with `Connection: close` and
  without the `Proxy-*` headers.
- **Masked before writing.** The values of `authorization`, `proxy-authorization`, `x-api-key`, `api-key`,
  `x-goog-api-key` and `x-auth-token` keep their scheme and length; cookies keep their names. In bodies (JSON,
  JSON quoted inside JSON, forms), in the query of the address and in the command line, the values of
  `SECRET_FIELDS` and `QUERY_FIELDS` of `masking.py` are replaced: an OAuth answer does not leave its tokens
  in the log. Everything else in a body is written as it was sent.
- **The program is looked up, not trusted.** The client's port gives the socket's inode in `/proc/net/tcp`,
  and the inode the process that holds it; `program` is the name of `/proc/<pid>/exe`. A process of another
  user (root under `sudo`) is not readable: its line has no `pid`, `program` or `command`.
- **The authority is the container's own.** `~/.local/state/sandbox/httptrace/` holds `ca.pem`, `ca.key`,
  one key for all host certificates and `hosts/<host>.pem`; it is made on first start and nothing outside the
  container trusts it. A host certificate lasts 365 days and is made again after 300.
