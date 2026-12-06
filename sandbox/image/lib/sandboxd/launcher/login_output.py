"""Read what a login wrote to its terminal: plain text, its link and the Codex one-time code."""

import re

HYPERLINK = re.compile(r"\x1b\]8;[^;\x07\x1b]*;([^\x07\x1b]*)(?:\x07|\x1b\\)")
ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[@-Z\\-_]")
URL = re.compile(r"https://[^\s\"'<>\x00-\x1f]+")
CODE = re.compile(r"\b[A-Z0-9]{4,}(?:-[A-Z0-9]{4,})+\b")


def plain_text(raw: str) -> str:
    """Remove the terminal's escape sequences and carriage returns.

    Args:
        raw: What the program wrote to its terminal.

    Returns:
        The text a person reads, a hyperlink's target kept before its label.
    """
    text = HYPERLINK.sub(lambda found: found.group(1) + " " if found.group(1) else "", raw)
    text = ESCAPES.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(char for char in text if char in "\n\t" or char >= " ")


def first_url(text: str) -> str | None:
    """Find the first https link of the output.

    Args:
        text: The plain output.

    Returns:
        The link without trailing punctuation, or None.
    """
    found = URL.search(text)
    return found.group().rstrip(".,;:)]}") if found else None


def device_code(text: str) -> str | None:
    """Find the one-time code Codex prints for its device login.

    Args:
        text: The plain output.

    Returns:
        The code, such as ABCD-12345, or None.
    """
    found = CODE.search(URL.sub(" ", text))
    return found.group() if found else None
