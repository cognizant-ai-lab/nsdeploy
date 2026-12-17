"""Caller-owned LLM credentials propagated across public MCP facade hops."""
from __future__ import annotations

import contextvars
from dataclasses import dataclass
from typing import Any
from typing import Mapping
from typing import Optional

from starlette.types import ASGIApp
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send


BYOK_AUTH_HEADER: str = "X-Nsdeploy-BYOK-Authorization"
BYOK_MODEL_HEADER: str = "X-Nsdeploy-BYOK-Model"


@dataclass(frozen=True, repr=False)
class ByokCredentials:
    """
    Caller-owned LLM credentials whose authorization value is redacted from repr.
    """

    authorization: str = ""
    model: str = ""

    @property
    def available(self) -> bool:
        """
        Report whether an authorization value is present.

        :return: True when the credentials carry an authorization value.
        """
        return bool(self.authorization)

    def __repr__(self) -> str:
        auth: str = "<redacted>" if self.authorization else ""
        return f"ByokCredentials(authorization={auth!r}, model={self.model!r})"


_CURRENT_BYOK: contextvars.ContextVar[Optional[ByokCredentials]] = contextvars.ContextVar(
    "nsdeploy_current_byok", default=None
)


def authorization_for_key(api_key: str) -> str:
    """
    Convert an API key into an HTTP Bearer authorization value.

    :param api_key: The raw API key, optionally already prefixed with "Bearer ".
    :return: The authorization value, or an empty string when no key is given.
    """
    key_text: str = str(api_key or "")
    value: str = key_text.strip()
    if not value:
        return ""
    lowered: str = value.lower()
    if lowered.startswith("bearer "):
        return value
    return f"Bearer {value}"


def byok_headers(api_key: str, model: str = "") -> dict[str, str]:
    """
    Build the BYOK request headers for an API key and optional model.

    :param api_key: The caller's API key.
    :param model: The optional model name.
    :return: The BYOK headers, or an empty dict when no key is given.
    """
    authorization: str = authorization_for_key(api_key)
    if not authorization:
        return {}
    headers: dict[str, str] = {BYOK_AUTH_HEADER: authorization}
    model_name: str = model.strip()
    if model_name:
        headers[BYOK_MODEL_HEADER] = model_name
    return headers


def forwarding_headers(credentials: Optional[ByokCredentials] = None) -> dict[str, str]:
    """
    Build the BYOK headers that forward credentials to the next facade hop.

    :param credentials: The credentials to forward; defaults to those bound to the current context.
    :return: The BYOK headers, or an empty dict when no credentials are available.
    """
    credentials = credentials or current_byok_credentials()
    if not credentials or not credentials.available:
        return {}
    headers: dict[str, str] = {BYOK_AUTH_HEADER: credentials.authorization}
    if credentials.model:
        headers[BYOK_MODEL_HEADER] = credentials.model
    return headers


def current_byok_credentials() -> Optional[ByokCredentials]:
    """
    Return the BYOK credentials bound to the current context.

    :return: The bound credentials, or None when none are bound.
    """
    return _CURRENT_BYOK.get()


def _credentials_from_scope(scope: Mapping[str, Any]) -> ByokCredentials:
    values: dict[str, str] = {}
    raw_name: bytes
    raw_value: bytes
    decoded_name: str = ""
    for raw_name, raw_value in scope.get("headers", []) or []:
        try:
            decoded_name = raw_name.decode("latin-1")
            name: str = decoded_name.lower()
            value: str = raw_value.decode("latin-1")
        except (AttributeError, UnicodeDecodeError):
            continue
        values[name] = value
    auth_key: str = BYOK_AUTH_HEADER.lower()
    auth_text: str = values.get(auth_key, "")
    authorization: str = auth_text.strip()
    model_key: str = BYOK_MODEL_HEADER.lower()
    model_text: str = values.get(model_key, "")
    model: str = model_text.strip()
    credentials: ByokCredentials = ByokCredentials(authorization=authorization, model=model)
    return credentials


class ByokContextMiddleware:
    """Bind caller BYOK headers to each stateful FastMCP session task."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        credentials: ByokCredentials = _credentials_from_scope(scope)
        token: contextvars.Token[Optional[ByokCredentials]] = _CURRENT_BYOK.set(credentials)
        try:
            await self.app(scope, receive, send)
        finally:
            _CURRENT_BYOK.reset(token)
