"""Data-only runner and MCP facade for deployed public nsDeploy networks.

The browser runtime remains the primary execution path.  This small server-side
runner can execute the same published network JSON inside a private steward or
expose it through MCP, using caller-owned credentials or a deterministic mock mode.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import hashlib
import json
import os
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from typing import Callable
from typing import Coroutine
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

import httpx
import uvicorn
from anyio.streams.memory import MemoryObjectReceiveStream
from anyio.streams.memory import MemoryObjectSendStream
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.shared.message import SessionMessage
from mcp.types import CallToolResult
from mcp.types import ListToolsResult
from mcp.types import Tool
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware

from nsdeploy.connection.byok import ByokCredentials
from nsdeploy.connection.byok import ByokContextMiddleware
from nsdeploy.connection.byok import current_byok_credentials
from nsdeploy.connection.byok import forwarding_headers
from nsdeploy.connection.site_manifest import SiteManifest


PUBLIC_SITE_CALL_BUDGET: int = 12
PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS: float = float(
    os.environ.get("NSDEPLOY_FACADE_SITE_TIMEOUT_SECONDS", "480")
)
MOCK_TOOL_CALLS_PER_AGENT: int = 1
_CONTEXT_MARKER: str = "\n\n__NSDEPLOY_PUBLIC_CONTEXT__:"
MAX_PUBLISHED_NETWORK_BYTES: int = 2 * 1024 * 1024


@dataclass
class PublishedNetwork:
    """
    A validated public network fetched from a deployed nsDeploy site.
    """
    site_base: str
    network: str
    front_man: str
    config: Dict[str, Any]

    @property
    def key(self) -> str:
        """
        Return the case-insensitive identity of this network.

        :return: The "<site_base>::<network>" key in lowercase.
        """
        key: str = f"{self.site_base}::{self.network}"
        return key.lower()


def _published_target(site_url: str) -> Tuple[str, str]:
    site_text: str = str(site_url)
    stripped: str = site_text.strip()
    parsed: urllib.parse.ParseResult = urllib.parse.urlparse(stripped)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("public agent site URL must use http or https")
    origin: str = f"{parsed.scheme}://{parsed.netloc}"
    path: str = parsed.path.rstrip("/")
    site_base: str
    requested: str
    if path:
        parent: str
        parent, _, requested = path.rpartition("/")
        site_base = origin + parent
    else:
        site_base, requested = origin, ""
    return site_base, requested


# pylint: disable-next=too-many-locals,too-many-branches,too-many-statements  # sequential payload validation
async def load_published_network(site_url: str) -> PublishedNetwork:
    """Fetch and validate one public network without executing publisher code."""
    site_base: str
    requested: str
    site_base, requested = _published_target(site_url)
    timeout: httpx.Timeout = _mcp_http_timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS)
    client: httpx.AsyncClient
    final_url: Any = None
    final_url_text: str = ""
    final_key: str = ""
    site_key: str = ""
    raw_network: Any = None
    config_key: str = ""
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        manifest_url: str = f"{site_base}/agent-manifest.json"
        manifest_response: httpx.Response = await client.get(manifest_url)
        manifest_response.raise_for_status()
        final_url = getattr(manifest_response, "url", manifest_url)
        final_url_text = str(final_url)
        final_key = _site_key(final_url_text)
        site_key = _site_key(site_base)
        if final_key != site_key:
            raise ValueError("published agent manifest redirected to another origin")
        if len(manifest_response.content) > MAX_PUBLISHED_NETWORK_BYTES:
            raise ValueError("published agent manifest is too large")
        manifest: Any = manifest_response.json()
        networks: Any = manifest.get("networks") if isinstance(manifest, dict) else None
        if not isinstance(networks, list) or not all(isinstance(item, dict) for item in networks):
            raise ValueError("published agent manifest has an invalid network list")
        if requested:
            entry: Optional[Dict[str, Any]] = next((item for item in networks if item.get("name") == requested), None)
        else:
            entry = networks[0] if len(networks) == 1 else None
        if not entry:
            names: str = ", ".join(str(item.get("name", "")) for item in networks) or "none"
            raise ValueError(
                f"no unique published network matching '{requested or '(site root)'}'; available: {names}"
            )
        raw_network = entry.get("name")
        network: str = str(raw_network or "")
        hocon: Any = entry.get("hocon")
        if not network or not isinstance(hocon, str) or not hocon:
            raise ValueError("published network entry is incomplete")
        config_url: str = urllib.parse.urljoin(site_base + "/", hocon)
        config_key = _site_key(config_url)
        site_key = _site_key(site_base)
        if config_key != site_key:
            raise ValueError("published network definition must stay on the site's origin")
        config_response: httpx.Response = await client.get(config_url)
        config_response.raise_for_status()
        final_url = getattr(config_response, "url", config_url)
        final_url_text = str(final_url)
        final_key = _site_key(final_url_text)
        site_key = _site_key(site_base)
        if final_key != site_key:
            raise ValueError("published network definition redirected to another origin")
        if len(config_response.content) > MAX_PUBLISHED_NETWORK_BYTES:
            raise ValueError("published network definition is too large")
        config: Any = config_response.json()
    tools: Any = config.get("tools") if isinstance(config, dict) else None
    if not isinstance(tools, list) or len(tools) > 200:
        raise ValueError("published network has an invalid tool list")
    # Public definitions are data, never import instructions. A static/deployed
    # network should contain agents only; Python class/toolbox entries fail closed.
    if any(not isinstance(item, dict) or "class" in item or "toolbox" in item for item in tools):
        raise ValueError("published network contains executable server-side tool definitions")
    agents: List[Dict[str, Any]] = [item for item in tools if item.get("name") and "instructions" in item]
    if not agents:
        raise ValueError("published network contains no runnable agents")
    raw_front_man: Any = entry.get("front_man")
    front_man: str = str(raw_front_man or agents[0]["name"])
    if not any(item.get("name") == front_man for item in agents):
        raise ValueError(f"published front-man agent '{front_man}' was not found")
    return PublishedNetwork(site_base, network, front_man, config)


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_text(item.get("text", item)) if isinstance(item, dict) else _text(item) for item in value)
    return json.dumps(value, default=str)


def _safe_name(value: str) -> str:
    encoded: bytes = value.encode("utf-8")
    digest: Any = hashlib.sha1(encoded)
    hex_digest: str = digest.hexdigest()
    short_digest: str = hex_digest[:10]
    return "mcp_" + short_digest


def _site_key(value: str) -> str:
    parsed: urllib.parse.ParseResult = urllib.parse.urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    origin: str = f"{parsed.scheme}://{parsed.netloc}"
    trimmed: str = origin.rstrip("/")
    return trimmed.lower()


def _is_public_site_ref(value: str) -> bool:
    value_text: str = str(value)
    parsed: urllib.parse.ParseResult = urllib.parse.urlparse(value_text)
    path: str = parsed.path.rstrip("/")
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.netloc)
        and not path.endswith("/mcp")
        and "/_mcp/" not in path
        and "/ext-mcp/" not in path
    )


def _mcp_http_timeout(seconds: float) -> httpx.Timeout:
    short: float = min(30.0, seconds)
    return httpx.Timeout(seconds, connect=short, pool=short)


def _pack_context(request: str, visited_sites: set[str], remaining_calls: int) -> str:
    context: Dict[str, Any] = {
        "visited_sites": sorted(visited_sites),
        "remaining_calls": max(0, remaining_calls),
    }
    context_text: str = json.dumps(context, separators=(",", ":"))
    context_bytes: bytes = context_text.encode()
    encoded_bytes: bytes = base64.urlsafe_b64encode(context_bytes)
    encoded: str = encoded_bytes.decode()
    return f"{request}{_CONTEXT_MARKER}{encoded}"


def _unpack_context(request: str) -> Tuple[str, set[str], int]:
    if _CONTEXT_MARKER not in request:
        return request, set(), PUBLIC_SITE_CALL_BUDGET
    clean_request: str
    encoded: str
    clean_request, encoded = request.rsplit(_CONTEXT_MARKER, 1)
    encoded_bytes: bytes = b""
    decoded_bytes: bytes = b""
    decoded_text: str = ""
    try:
        encoded_bytes = encoded.encode()
        decoded_bytes = base64.urlsafe_b64decode(encoded_bytes)
        decoded_text = decoded_bytes.decode()
        context: Any = json.loads(decoded_text)
    except (ValueError, UnicodeError, binascii.Error):
        return request, set(), PUBLIC_SITE_CALL_BUDGET
    if not isinstance(context, dict):
        return request, set(), PUBLIC_SITE_CALL_BUDGET
    visited: set[str] = {str(item) for item in context.get("visited_sites", []) if isinstance(item, str)}
    raw_remaining: Any = None
    remaining_value: int = 0
    try:
        raw_remaining = context.get("remaining_calls", PUBLIC_SITE_CALL_BUDGET)
        remaining_value = int(raw_remaining)
        remaining: int = max(0, remaining_value)
    except (TypeError, ValueError):
        remaining = PUBLIC_SITE_CALL_BUDGET
    return clean_request, visited, remaining


class NetworkRunner:  # pylint: disable=too-many-instance-attributes
    """Run published network data for a private steward or public MCP caller.

    The public facade deliberately has no server-owned LLM credential. Private
    fetch-and-run supplies explicit steward credentials, while facade execution uses
    the caller's BYOK context. The launcher scrubs provider credentials from the
    public facade process.
    """

    # pylint: disable-next=too-many-arguments  # keyword-only options
    def __init__(self, config: Dict[str, Any], site_base: str, upstream: str, max_steps: int = 8,
                 *, credentials: Optional[ByokCredentials] = None,
                 public_network_mode: str = "mcp", network_name: str = "",
                 denied_origins: Optional[set[str]] = None) -> None:
        self.config: Dict[str, Any] = config
        self.site_base: str = site_base.rstrip("/")
        self.upstream: str = upstream.rstrip("/")
        self.credentials: Optional[ByokCredentials] = credentials
        self.public_network_mode: str = public_network_mode
        self.network_name: str = network_name or "network"
        network_id: str = f"{self.site_base}::{self.network_name}"
        self.network_key: str = network_id.lower()
        self.denied_origins: set[str] = {
            origin for origin in (_site_key(item) for item in (denied_origins or set())) if origin
        }
        self.model: str = (
            os.environ.get("NSDEPLOY_FACADE_MODEL")
            or (config.get("llm_config", {}) or {}).get("model_name")
            or "gpt-4o"
        )
        self.max_steps: int = max_steps
        self.agents: Dict[str, Dict[str, Any]] = {
            item.get("name"): item for item in config.get("tools", []) or []
            if item.get("name") and "instructions" in item
        }
        self.mcp_cache: Dict[str, List[Dict[str, Any]]] = {}

    @classmethod
    async def from_public_site(cls, site_url: str, upstream: str, *,
                               credentials: Optional[ByokCredentials] = None,
                               denied_origins: Optional[set[str]] = None,
                               max_steps: int = 8) -> Tuple["NetworkRunner", PublishedNetwork]:
        """
        Fetch a public network and build a runner for it.

        :param site_url: The public site or network URL.
        :param upstream: The LLM endpoint base URL.
        :param credentials: The caller BYOK credentials, or None to use the request context.
        :param denied_origins: Origins the private web policy refuses.
        :param max_steps: The maximum LLM steps per agent.
        :return: The runner and the published network it runs.
        :raises PermissionError: If the site origin is denied.
        :raises ValueError: If the site URL or published network is invalid.
        """
        denied: set[str] = {
            origin for origin in (_site_key(item) for item in (denied_origins or set())) if origin
        }
        if _site_key(site_url) in denied:
            raise PermissionError(f"origin {_site_key(site_url)} is denied by the private web policy")
        published: PublishedNetwork = await load_published_network(site_url)
        if _site_key(published.site_base) in denied:
            raise PermissionError(f"origin {published.site_base} is denied by the private web policy")
        runner: NetworkRunner = cls(
            published.config, published.site_base, upstream, max_steps=max_steps,
            credentials=credentials, public_network_mode="fetch",
            network_name=published.network, denied_origins=denied_origins,
        )
        return runner, published

    def _active_credentials(self) -> Optional[ByokCredentials]:
        return self.credentials or current_byok_credentials()

    async def run(self, request: str, front_man: str) -> str:
        """
        Run a request through the network starting at its front-man agent.

        :param request: The caller request, optionally carrying packed public context.
        :param front_man: The name of the front-man agent.
        :return: The network's final text answer or an error message.
        """
        if front_man not in self.agents:
            return "Error: the deployed network has no front-man agent."
        credentials: Optional[ByokCredentials] = self._active_credentials()
        if not self.upstream.startswith("mock://") and not (credentials and credentials.available):
            return (
                "Error: caller BYOK credentials are required for this public agent site. "
                "The private steward must provide them for local execution."
            )
        clean_request: str
        visited_sites: set[str]
        remaining_calls: int
        clean_request, visited_sites, remaining_calls = _unpack_context(request)
        current_site: str = self.network_key if self.public_network_mode == "fetch" else _site_key(self.site_base)
        if current_site:
            visited_sites.add(current_site)
        budget: Dict[str, int] = {"remaining": remaining_calls}
        return await self._run_agent(front_man, clean_request, 0, visited_sites, budget)

    async def _run_agent(self, name: str, request: str, depth: int,  # pylint: disable=too-many-locals
                         visited_sites: set[str], budget: Dict[str, int]) -> str:
        if depth > 5:
            return "The public network reached its delegation depth limit."
        agent: Dict[str, Any] = self.agents[name]
        tools: List[Dict[str, Any]] = await self._tools_for(agent)
        raw_instructions: Any = agent.get("instructions", "")
        instructions: str = str(raw_instructions)
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": request},
        ]
        raw_calls: Optional[List[Dict[str, Any]]] = None
        raw_content: Any = None
        content_text: str = ""
        raw_arguments: Optional[str] = None
        for _ in range(self.max_steps):
            reply: Dict[str, Any] = await self._complete(messages, tools)
            message: Dict[str, Any] = reply.get("message", {})
            raw_calls = message.get("tool_calls")
            calls: List[Dict[str, Any]] = raw_calls or []
            if not calls:
                raw_content = message.get("content", "")
                content_text = _text(raw_content)
                return content_text or "The public network returned no text."
            assistant: Dict[str, Any] = {"role": "assistant", "content": message.get("content"), "tool_calls": calls}
            messages.append(assistant)
            call: Dict[str, Any]
            for call in calls:
                function: Dict[str, Any] = call.get("function", {})
                tool_name: str = function.get("name", "")
                try:
                    raw_arguments = function.get("arguments")
                    arguments: Dict[str, Any] = json.loads(raw_arguments or "{}")
                except json.JSONDecodeError:
                    arguments = {"request": function.get("arguments", "")}
                result: str = await self._call_tool(tool_name, arguments, tools, depth,
                                                    visited_sites, budget)
                messages.append({"role": "tool", "tool_call_id": call.get("id", tool_name),
                                 "name": tool_name, "content": result})
        return "The public network reached its tool-step limit without a final answer."

    async def _tools_for(self, agent: Dict[str, Any]) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        ref: Any
        raw_refs: Optional[List[Any]] = agent.get("tools", [])
        refs: List[Any] = raw_refs or []
        raw_function: Optional[Dict[str, Any]] = None
        raw_parameters: Optional[Dict[str, Any]] = None
        parameters: Dict[str, Any] = {}
        ref_text: str = ""
        ref_key: str = ""
        for ref in refs:
            if ref in self.agents:
                spec: Dict[str, Any] = self.agents[ref]
                raw_function = spec.get("function", {})
                function: Dict[str, Any] = raw_function or {}
                raw_parameters = function.get("parameters")
                parameters = raw_parameters or {
                    "type": "object", "properties": {"request": {"type": "string"}},
                    "required": ["request"]
                }
                result.append({"name": ref, "description": function.get("description", ref),
                               "parameters": parameters, "kind": "agent"})
                continue
            ref_text = str(ref)
            ref_key = _site_key(ref_text)
            if ref_key in self.denied_origins:
                continue
            endpoint: str = self._mcp_endpoint(ref)
            if not endpoint:
                continue
            if _is_public_site_ref(ref_text):
                if self.public_network_mode == "fetch":
                    result.append({
                        "name": f"{_safe_name(str(ref))}__invoke_network",
                        "description": "Run the linked public agent network locally.",
                        "parameters": {
                            "type": "object",
                            "properties": {"request": {"type": "string"}},
                            "required": ["request"],
                        },
                        "kind": "network",
                        "endpoint": str(ref),
                    })
                    continue
                result.append({
                    "name": f"{_safe_name(endpoint)}__invoke_network",
                    "description": "Invoke the linked public agent site.",
                    "parameters": {
                        "type": "object",
                        "properties": {"request": {"type": "string"}},
                        "required": ["request"],
                    },
                    "kind": "mcp",
                    "endpoint": endpoint,
                    "remote_name": "invoke_network",
                })
                continue
            item: Dict[str, Any]
            for item in await self._discover_mcp(endpoint):
                result.append(item)
        return result

    def _mcp_endpoint(self, ref: str) -> str:
        ref_text: str = str(ref)
        parsed: urllib.parse.ParseResult = urllib.parse.urlparse(ref_text)
        if parsed.scheme not in ("http", "https"):
            return ""
        path: str = parsed.path.rstrip("/")
        trimmed: str = ""
        if path.endswith("/mcp"):
            trimmed = ref_text.rstrip("/")
            return trimmed
        return f"{parsed.scheme}://{parsed.netloc}/mcp"

    async def _discover_mcp(self, endpoint: str) -> List[Dict[str, Any]]:
        if endpoint in self.mcp_cache:
            return self.mcp_cache[endpoint]
        client: httpx.AsyncClient
        read: MemoryObjectReceiveStream[SessionMessage | Exception]
        write: MemoryObjectSendStream[SessionMessage]
        session: ClientSession
        response: ListToolsResult
        timeout: httpx.Timeout
        try:
            async with asyncio.timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS):
                timeout = _mcp_http_timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS)
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=True,
                ) as client:
                    async with streamable_http_client(
                        endpoint, http_client=client, terminate_on_close=False
                    ) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            response = await session.list_tools()
            items: List[Dict[str, Any]] = []
            tool: Tool
            for tool in response.tools:
                name: str = f"{_safe_name(endpoint)}__{tool.name}"
                items.append({"name": name, "description": tool.description or tool.name,
                              "parameters": tool.inputSchema or {"type": "object"},
                              "kind": "mcp", "endpoint": endpoint, "remote_name": tool.name})
            self.mcp_cache[endpoint] = items
            return items
        except Exception:  # pylint: disable=broad-exception-caught; an unreachable server contributes no tools
            self.mcp_cache[endpoint] = []
            return []

    # One dispatcher per tool kind.
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
    async def _call_tool(self, name: str,  # pylint: disable=too-many-return-statements,too-many-statements
                         arguments: Dict[str, Any], tools: List[Dict[str, Any]],
                         depth: int, visited_sites: set[str], budget: Dict[str, int]) -> str:
        spec: Optional[Dict[str, Any]] = next((item for item in tools if item["name"] == name), None)
        if not spec:
            return f"Unknown public-network tool: {name}"
        request_text: str = ""
        if spec["kind"] == "agent":
            request: Any = arguments.get("request") or arguments.get("inquiry") or next(iter(arguments.values()), "")
            request_text = _text(request)
            return await self._run_agent(name, request_text, depth + 1,
                                         visited_sites, budget)
        if spec["kind"] == "network":
            request = arguments.get("request") or arguments.get("inquiry") or next(iter(arguments.values()), "")
            if budget["remaining"] <= 0:
                return "Public-site call budget exhausted for this request."
            child: NetworkRunner
            published: PublishedNetwork
            child_credentials: Optional[ByokCredentials] = None
            try:
                child_credentials = self._active_credentials()
                child, published = await self.from_public_site(
                    spec["endpoint"], self.upstream, credentials=child_credentials,
                    denied_origins=self.denied_origins, max_steps=self.max_steps,
                )
                if published.key in visited_sites:
                    return f"Skipped recursive call to public network {published.key}."
                budget["remaining"] -= 1
                next_visited: set[str] = set(visited_sites)
                next_visited.add(published.key)
                request_text = _text(request)
                return await child._run_agent(  # pylint: disable=protected-access; same class
                    published.front_man, request_text, depth + 1, next_visited, budget,
                )
            except PermissionError as exc:
                return f"Public network denied: {exc}"
            except Exception as exc:  # pylint: disable=broad-exception-caught; tool returns any failure as text
                return f"Public network call failed: {exc}"
        endpoint: str = spec.get("endpoint", "")
        target_site: str = _site_key(endpoint)
        if spec.get("remote_name") == "invoke_network":
            if target_site in visited_sites:
                return f"Skipped recursive call to public site {target_site}."
            if budget["remaining"] <= 0:
                return "Public-site call budget exhausted for this request."
            budget["remaining"] -= 1
            next_visited = set(visited_sites)
            next_visited.add(target_site)
            arguments = dict(arguments)
            if "request" in arguments:
                request_text = _text(arguments["request"])
                arguments["request"] = _pack_context(
                    request_text, next_visited, budget["remaining"]
                )
        client: httpx.AsyncClient
        read: MemoryObjectReceiveStream[SessionMessage | Exception]
        write: MemoryObjectSendStream[SessionMessage]
        session: ClientSession
        result: CallToolResult
        timeout: httpx.Timeout
        content_texts: List[Any] = []
        answer: str = ""
        try:
            async with asyncio.timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS):
                client_headers: Dict[str, str] = (
                    forwarding_headers()
                    if spec.get("remote_name") == "invoke_network"
                    else {}
                )
                timeout = _mcp_http_timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS)
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=True,
                    headers=client_headers,
                ) as client:
                    async with streamable_http_client(
                        spec["endpoint"], http_client=client, terminate_on_close=False
                    ) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            result = await session.call_tool(spec["remote_name"], arguments)
            content_texts = [getattr(item, "text", str(item)) for item in result.content]
            answer = _text(content_texts)
            return answer
        except TimeoutError:
            return (f"MCP tool call timed out after {PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS} seconds: "
                    f"{spec.get('endpoint', '')}")
        except Exception as exc:  # pylint: disable=broad-exception-caught; tool returns any failure as text
            return f"MCP tool call failed: {exc}"

    # pylint: disable-next=too-many-locals
    async def _complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Dict[str, Any]:
        if self.upstream.startswith("mock://"):
            called: set[Optional[str]] = {item.get("name") for item in messages if item.get("role") == "tool"}
            available: List[Dict[str, Any]] = [item for item in tools if item["name"] not in called]
            last_user: Any = None
            first_parameters: Optional[Dict[str, Any]] = None
            parameters: Dict[str, Any] = {}
            required_names: Optional[List[str]] = None
            if available and len(called) < MOCK_TOOL_CALLS_PER_AGENT:
                first: Dict[str, Any] = available[0]
                last_user = next((item.get("content") for item in reversed(messages)
                                  if item.get("role") == "user"), "")
                text: str = _text(last_user)
                first_parameters = first.get("parameters")
                parameters = first_parameters or {}
                required_names = parameters.get("required")
                required: List[str] = required_names or ["request"]
                args: Dict[str, str] = {key: text for key in required}
                return {"message": {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "facade_call_" + first["name"], "type": "function",
                    "function": {"name": first["name"], "arguments": json.dumps(args)},
                }]}}
            results: List[str] = [_text(item.get("content", "")) for item in messages if item.get("role") == "tool"]
            joined: str = " ".join(results)
            summary: str = joined[:4000]
            return {"message": {"role": "assistant", "content":
                                "(facade mock) " + summary}}
        credentials: Optional[ByokCredentials] = self._active_credentials()
        if not credentials or not credentials.available:
            return {"message": {"role": "assistant", "content":
                    "Facade LLM failed: caller BYOK credentials are required."}}
        body: Dict[str, Any] = {"model": credentials.model or self.model,
                                "messages": messages, "stream": False}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": item["name"],
                                                               "description": item.get("description", item["name"]),
                                                               "parameters": item.get("parameters")
                                                               or {"type": "object"}}} for item in tools]
        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "Authorization": credentials.authorization,
        }
        client: httpx.AsyncClient
        timeout: httpx.Timeout
        body_text: str = ""
        content: bytes = b""
        choices: List[Dict[str, Any]] = []
        first_choice: Dict[str, Any] = {}
        reply_message: Dict[str, Any] = {}
        try:
            async with asyncio.timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS):
                timeout = _mcp_http_timeout(PUBLIC_MCP_REQUEST_TIMEOUT_SECONDS)
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=True,
                ) as client:
                    body_text = json.dumps(body)
                    content = body_text.encode()
                    response: httpx.Response = await client.post(
                        self.upstream + "/chat/completions",
                        content=content,
                        headers=headers,
                    )
                    response.raise_for_status()
                    payload: Dict[str, Any] = response.json()
            choices = payload.get("choices", [{}])
            first_choice = choices[0]
            reply_message = first_choice.get("message", {})
            return {"message": reply_message}
        except (httpx.HTTPError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            return {"message": {"role": "assistant", "content": f"Facade LLM failed: {exc}"}}


async def _serve(config: Dict[str, Any], site_base: str, upstream: str, port: int, front_man: str) -> None:
    runner: NetworkRunner = NetworkRunner(config, site_base, upstream)
    mcp: FastMCP = FastMCP("nsdeploy-public-facade", port=port)

    async def invoke_network(request: str) -> str:
        return await runner.run(request, front_man)

    register: Callable[[Callable[..., Any]], Callable[..., Any]] = mcp.tool(
        name="invoke_network",
        description="Invoke this public agent network on behalf of a caller.")
    register(invoke_network)
    app: Starlette = mcp.streamable_http_app()
    app.add_middleware(ByokContextMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["Mcp-Session-Id", "mcp-session-id"])
    server_config: uvicorn.Config = uvicorn.Config(app, host=mcp.settings.host, port=port, log_level="warning")
    server: uvicorn.Server = uvicorn.Server(server_config)
    await server.serve()


def main() -> int:
    """
    Run the public MCP facade from command-line arguments.

    :return: The process exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Run the nsDeploy public MCP facade.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--site-base", required=True)
    parser.add_argument("--front-man", default=None,
                        help="front-man agent; defaults to the one in the site's agent-manifest.json")
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--upstream", default="mock://nsdeploy")
    args: argparse.Namespace = parser.parse_args()
    config_path: Path = Path(args.config)
    config_text: str = config_path.read_text(encoding="utf-8")
    config: Dict[str, Any] = json.loads(config_text)
    front_man: str = args.front_man or SiteManifest.front_man(config_path)
    serve_coroutine: Coroutine[Any, Any, None] = _serve(config, args.site_base, args.upstream, args.port, front_man)
    asyncio.run(serve_coroutine)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
