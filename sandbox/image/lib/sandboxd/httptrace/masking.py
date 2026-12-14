"""What the recorder hides before it writes a line: secret headers, and secret fields of bodies and addresses."""

from __future__ import annotations

import re

SECRET_HEADERS = frozenset(
    ("authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "x-auth-token")
)
SECRET_FIELDS = (
    "access_token",
    "refresh_token",
    "id_token",
    "session_token",
    "token",
    "client_secret",
    "secret",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "private_key",
    "code_verifier",
    "authorization",
)
QUERY_FIELDS = (*SECRET_FIELDS, "key", "sig", "signature")
JSON_FIELD = re.compile(rf'("(?:{"|".join(SECRET_FIELDS)})"\s*:\s*")((?:[^"\\]|\\.)*)', re.IGNORECASE)
NESTED_FIELD = re.compile(rf'(\\"(?:{"|".join(SECRET_FIELDS)})\\"\s*:\s*\\")([^"\\]*)', re.IGNORECASE)
FORM_FIELD = re.compile(rf"((?:^|(?<=&))(?:{'|'.join(SECRET_FIELDS)})=)([^&]*)", re.IGNORECASE)
QUERY_FIELD = re.compile(rf"((?:^|(?<=&))(?:{'|'.join(QUERY_FIELDS)})=)([^&]*)", re.IGNORECASE)


def hidden(found: re.Match[str]) -> str:
    """Replace the secret a pattern found and keep what names it.

    Args:
        found: A match whose first group is the name and second group the secret.

    Returns:
        The name followed by how long the secret was.
    """
    return f"{found.group(1)}[masked, {len(found.group(2))} characters]"


def masked(name: str, value: str) -> str:
    """Hide the secret of a header's value and keep what says which kind it is.

    Args:
        name: The header's name in lower case.
        value: Its value.

    Returns:
        The value to write down.
    """
    if name in ("cookie", "set-cookie"):
        first, *rest = value.split(";") if name == "set-cookie" else [value]
        pairs = [f"{part.split('=')[0].strip()}=[masked]" for part in first.split(";") if part.strip()]
        return "; ".join(pairs + [part.strip() for part in rest])
    if name in SECRET_HEADERS:
        scheme, space, secret = value.partition(" ")
        return f"{scheme} [masked, {len(secret)} characters]" if space else f"[masked, {len(value)} characters]"
    return value


def masked_text(text: str, kind: str) -> str:
    """Hide the fields of a body that carry a credential, such as the tokens of an OAuth answer.

    Args:
        text: The body as text.
        kind: The message's Content-Type in lower case.

    Returns:
        The text with the values of SECRET_FIELDS replaced: in JSON, in JSON quoted inside JSON, and in a form.
    """
    if "x-www-form-urlencoded" in kind:
        return FORM_FIELD.sub(hidden, text)
    return NESTED_FIELD.sub(hidden, JSON_FIELD.sub(hidden, text))


def masked_target(path: str) -> str:
    """Hide the parameters of a request's address that carry a credential.

    Args:
        path: The path with its query.

    Returns:
        The path with the values of QUERY_FIELDS replaced.
    """
    before, mark, query = path.partition("?")
    return before + mark + QUERY_FIELD.sub(hidden, query)
