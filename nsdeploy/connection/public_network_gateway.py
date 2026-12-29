"""Private Neuro-SAN coded tool for running public nsDeploy agent networks.

This is intentionally a deny-list gateway.  A steward is an operator-owned
network, so its policy belongs to the operator's server environment rather than
to the public site's published links. Published networks are fetched as data and
run locally; the public MCP facade remains a compatibility fallback.
"""
from __future__ import annotations

import asyncio
import json
import os
import urllib.parse
import urllib.request
from http.client import HTTPResponse
from typing import Any
from typing import Dict
from typing import Iterator
from typing import List

import httpx
from anyio.streams.memory import MemoryObjectReceiveStream
from anyio.streams.memory import MemoryObjectSendStream
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.message import SessionMessage
from mcp.types import CallToolResult
from mcp.types import ListToolsResult
from mcp.types import Tool
from neuro_san.interfaces.coded_tool import CodedTool

from nsdeploy.connection.byok import ByokCredentials
from nsdeploy.connection.byok import authorization_for_key
from nsdeploy.connection.byok import byok_headers
from nsdeploy.connection.facade import NetworkRunner
from nsdeploy.connection.facade import PublishedNetwork


PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS: float = float(
    os.environ.get("NSDEPLOY_STEWARD_SITE_TIMEOUT_SECONDS", "720")
)


def _origin(url: str) -> str:
    parsed: urllib.parse.ParseResult = urllib.parse.urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""


def _mcp_http_timeout(seconds: float) -> httpx.Timeout:
    short: float = min(30.0, seconds)
    return httpx.Timeout(seconds, connect=short, pool=short)


class PublicAgentNetworkGateway(CodedTool):
    """Fetch a public nsDeploy network and run it inside the private environment."""

    # pylint: disable-next=too-many-locals,too-many-return-statements  # flat validation and fallback flow
    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        raw_site_url: Any = args.get("site_url", "")
        site_url_text: str = str(raw_site_url)
        site_url: str = site_url_text.strip()
        raw_request: Any = args.get("request", "")
        request_text: str = str(raw_request)
        request: str = request_text.strip()
        if not site_url or not request:
            return "Error: site_url and request are required."
        site_parsed: urllib.parse.ParseResult = urllib.parse.urlparse(site_url)
        if site_parsed.scheme not in ("http", "https") or not site_parsed.netloc:
            return "Error: site_url must resolve to an http(s) public agent site."
        deny_text: str = os.environ.get("NSDEPLOY_STEWARD_DENY_ORIGINS", "")
        deny_items: List[str] = deny_text.split(",")
        denied: set[str] = {
            item.strip().rstrip("/")
            for item in deny_items
            if item.strip()
        }
        site_origin: str = _origin(site_url)
        site_origin_key: str = site_origin.rstrip("/")
        if site_origin_key in denied:
            return "Denied by the steward's NSDEPLOY_STEWARD_DENY_ORIGINS policy."
        steward_key_text: str = os.environ.get("NSDEPLOY_STEWARD_BYOK_API_KEY", "")
        steward_key: str = steward_key_text.strip()
        api_key: str = steward_key or os.environ.get("OPENAI_API_KEY", "").strip()
        model_text: str = os.environ.get("NSDEPLOY_STEWARD_BYOK_MODEL", "gpt-4o")
        model: str = model_text.strip()
        caller_headers: dict[str, str] = byok_headers(api_key, model)
        if not caller_headers:
            return (
                "Error: caller BYOK credentials are required. Set "
                "NSDEPLOY_STEWARD_BYOK_API_KEY (or OPENAI_API_KEY) on the private Neuro-SAN server."
            )
        llm_upstream_text: str = os.environ.get("NSDEPLOY_STEWARD_LLM_UPSTREAM", "")
        llm_upstream: str = llm_upstream_text.strip()
        chosen_upstream: str = (
            llm_upstream
            or os.environ.get("OPENAI_BASE_URL", "").strip()
            or "https://api.openai.com/v1"
        )
        upstream: str = chosen_upstream.rstrip("/")
        authorization: str = authorization_for_key(api_key)
        credentials: ByokCredentials = ByokCredentials(authorization, model)

        runner: NetworkRunner
        published: PublishedNetwork
        try:
            async with asyncio.timeout(PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS):
                runner, published = await NetworkRunner.from_public_site(
                    site_url, upstream, credentials=credentials, denied_origins=denied,
                )
                return await runner.run(request, published.front_man)
        except TimeoutError:
            return (
                f"Public agent site timed out after {PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS:g} seconds; "
                "do not retry it in this turn."
            )
        except Exception as fetch_exc:  # pylint: disable=broad-exception-caught; any failure tries the MCP fallback
            # Older nsDeploy sites may publish only the MCP facade contract. Keep
            # them reachable while fetch-and-run becomes the default.
            fallback: str = await self._invoke_mcp(site_url, request, caller_headers, denied)
            if not fallback.startswith("Public agent site call failed:"):
                return fallback
            return f"Public agent network load failed: {fetch_exc}. MCP fallback: {fallback}"

    async def _invoke_mcp(self, site_url: str, request: str,  # pylint: disable=too-many-locals
                          caller_headers: Dict[str, str], denied: set[str]) -> str:
        endpoint: str = await asyncio.to_thread(self._endpoint_for, site_url)
        parsed: urllib.parse.ParseResult = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "Public agent site call failed: invalid MCP endpoint."
        endpoint_origin: str = _origin(endpoint)
        endpoint_origin_key: str = endpoint_origin.rstrip("/")
        if endpoint_origin_key in denied:
            return "Denied by the steward's NSDEPLOY_STEWARD_DENY_ORIGINS policy."
        client: httpx.AsyncClient
        read: MemoryObjectReceiveStream[SessionMessage | Exception]
        write: MemoryObjectSendStream[SessionMessage]
        session: ClientSession
        try:
            # Do not wait indefinitely for a remote public network. Disabling
            # automatic DELETE on context exit also lets cancellation interrupt
            # a long-lived SSE stream immediately; a timed-out request must not
            # hold the private steward's whole execution open.
            async with asyncio.timeout(PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS):
                timeout: httpx.Timeout = _mcp_http_timeout(PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS)
                async with httpx.AsyncClient(
                    timeout=timeout, follow_redirects=True, headers=caller_headers
                ) as client:
                    async with streamable_http_client(
                        endpoint, http_client=client, terminate_on_close=False
                    ) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            listed: ListToolsResult = await session.list_tools()
                            tools: List[Tool] = listed.tools
                            if not tools:
                                return "Error: the public site exposed no MCP tools."
                            tool: Tool = next((item for item in tools if item.name == "invoke_network"), tools[0])
                            schema: Dict[str, Any] = tool.inputSchema or {}
                            fields: Dict[str, Any] = schema.get("properties", {}) or {}
                            argument_name: str = "request"
                            field_names: Iterator[str] = iter(fields)
                            if "request" not in fields:
                                argument_name = next(field_names, "request")
                            result: CallToolResult = await session.call_tool(tool.name, {argument_name: request})
            contents: List[Any] = result.content or []
            joined: str = " ".join(getattr(item, "text", str(item)) for item in contents)
            return joined
        except TimeoutError:
            return (
                f"Public agent site timed out after {PUBLIC_SITE_REQUEST_TIMEOUT_SECONDS:g} seconds; "
                "do not retry it in this turn."
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught; tool returns any failure as text
            return f"Public agent site call failed: {exc}"

    @staticmethod
    def _endpoint_for(site_url: str) -> str:
        parsed: urllib.parse.ParseResult = urllib.parse.urlparse(site_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return ""
        trimmed_path: str = parsed.path.rstrip("/")
        if trimmed_path.endswith("/mcp"):
            return site_url.rstrip("/")
        root: str = f"{parsed.scheme}://{parsed.netloc}"
        response: HTTPResponse
        descriptor_bytes: bytes = b""
        descriptor_text: str = ""
        try:
            with urllib.request.urlopen(root + "/.well-known/nsdeploy-agent.json", timeout=40) as response:
                descriptor_bytes = response.read()
                descriptor_text = descriptor_bytes.decode("utf-8")
                descriptor: Dict[str, Any] = json.loads(descriptor_text)
            endpoint: Any = descriptor.get("endpoint")
            if isinstance(endpoint, str) and endpoint:
                return urllib.parse.urljoin(root + "/", endpoint)
        except Exception:  # pylint: disable=broad-exception-caught; descriptor is optional, fall back to /mcp
            pass
        return root + "/mcp"


class PublicAgentMcpGateway(PublicAgentNetworkGateway):
    """Backward-compatible class name for previously generated private stewards."""
