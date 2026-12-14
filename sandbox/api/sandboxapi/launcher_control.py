"""Call the launcher's account routes with the control token."""

from typing import Any

import httpx

from .context import Context
from .errors import AdminError

# the launcher's answer for the admin: a refused request keeps its meaning, anything else is a bad gateway
STATUSES = {400: 422, 404: 404, 409: 409}
ANSWER_TIMEOUT_S = 10


def control_token(state: Context) -> str:
    """Read the token that opens the launcher's account routes.

    Args:
        state: The runtime services.

    Returns:
        The token.
    """
    try:
        token = state.settings.control_token_file.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise AdminError(502, f"The launcher's control token cannot be read ({error.strerror}).") from error
    if not token:
        raise AdminError(502, "The launcher's control token is empty.")
    return token


def call_launcher(
    state: Context, method: str, path: str, body: dict[str, Any] | None = None, timeout_s: float = ANSWER_TIMEOUT_S
) -> dict[str, Any]:
    """Send one request to the launcher and wait for its answer.

    Args:
        state: The runtime services.
        method: The HTTP method.
        path: The route, such as /accounts/status.
        body: The JSON body, if any.
        timeout_s: How long the answer is waited for.

    Returns:
        The launcher's JSON answer.
    """
    url = state.settings.launcher_url.rstrip("/") + path
    headers = {"Authorization": f"Bearer {control_token(state)}"}
    try:
        response = state.launcher.request(method, url, json=body, headers=headers, timeout=timeout_s)
    except httpx.HTTPError as error:
        raise AdminError(502, f"The launcher cannot be reached at {state.settings.launcher_url}.") from error
    try:
        document = response.json()
    except ValueError:
        document = None
    if response.status_code == 401:
        raise AdminError(502, "The launcher refused the control token.")
    if response.status_code >= 400:
        message = document.get("error") if isinstance(document, dict) else None
        detail = str(message or response.reason_phrase or response.status_code)
        raise AdminError(STATUSES.get(response.status_code, 502), f"The launcher answered: {detail}.")
    if not isinstance(document, dict):
        raise AdminError(502, "The launcher's answer is not a JSON object.")
    return document
