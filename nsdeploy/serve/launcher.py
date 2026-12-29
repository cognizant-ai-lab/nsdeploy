"""
Launch the deployed site: one static origin that serves the generated site + the
neuro-san-web runtime, an OpenAI-compatible MOCK LLM router and a BYOK pass-through
proxy (both same-origin under /v1 and /byok/v1), plus the public MCP facade
subprocess. No neuro-san server is involved, and no Python coded tool runs.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from typing import Dict
from typing import Iterator
from typing import List
from typing import Mapping
from typing import Optional
from typing import Set
from typing import Tuple
from typing import Type
from typing import Union

from nsdeploy.connection.byok import BYOK_AUTH_HEADER
from nsdeploy.connection.byok import BYOK_MODEL_HEADER
from nsdeploy.commerce.service import CommerceSite
from nsdeploy.commerce.service import from_plan
from nsdeploy.plan.deployment_plan import DeploymentPlan

# The vendored neuro-san-web browser runtime (self-contained ES modules) ships inside
# the package as data so editable and regular installs both find it. Overridable via
# Launcher.serve(..., runtime_dir=...) / --runtime-dir.
DEFAULT_RUNTIME_DIR: Path = Path(__file__).resolve().parent.parent / "runtime"
# The runtime on the neuro-san TS package, served in place of runtime/index.js unless
# nsdeploy runs with --use-ts-package false. It imports the shared parts from the folder above.
TS_PACKAGE_DIR: str = "ts-package"
MIME: Dict[str, str] = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".map": "application/json",
}
WORKER_CSP: str = "default-src 'none'; script-src blob:; connect-src 'none'; worker-src 'none'"
MCP_PROXY_TIMEOUT_SECONDS: int = 480
UPSTREAM_REQUEST_TIMEOUT_SECONDS: int = 480
MODEL_CATALOG_TIMEOUT_SECONDS: int = 120

# A served site must never use an LLM credential configured on the host: every real
# completion carries the visitor's (or MCP caller's) own key. These patterns identify
# provider credentials and provider endpoints that must not leak into the facade
# subprocess. Non-secret settings (NSDEPLOY_FACADE_UPSTREAM, NSDEPLOY_FACADE_MODEL,
# timeouts, PATH, PYTHONPATH) are kept.
_SCRUB_PREFIXES: Tuple[str, ...] = ("OPENAI_", "ANTHROPIC_", "AZURE_OPENAI_", "GEMINI_", "GOOGLE_API_",
                                    "NSDEPLOY_STEWARD_BYOK_")
_SCRUB_SUFFIXES: Tuple[str, ...] = ("_API_KEY", "_API_TOKEN", "_SECRET_KEY")
_SCRUB_EXACT: Set[str] = {"GOOGLE_APPLICATION_CREDENTIALS", "NSDEPLOY_FACADE_API_KEY"}


def scrubbed_env(base: Mapping[str, str]) -> Dict[str, str]:
    """Copy of `base` without LLM-provider credentials or provider endpoints."""
    return {
        name: value for name, value in base.items()
        if not (name in _SCRUB_EXACT
                or name.startswith(_SCRUB_PREFIXES)
                or name.endswith(_SCRUB_SUFFIXES))
    }


# pylint: disable-next=too-many-arguments,too-many-positional-arguments  # each value shapes the facade argv
def _facade_command(python_exe: str, site_dir: Path, plan: DeploymentPlan, port: int,
                    facade_port: int, facade_upstream: str,
                    site_base: Optional[str] = None) -> List[str]:
    """argv for the public MCP facade subprocess. It carries no credential: the facade
    only ever uses the caller's BYOK headers. HOCON-derived names such as the front-man
    stay out of argv; the facade reads them from the site's agent-manifest.json."""
    config_path: Path = site_dir / f"{plan.network_name}.network.json"
    base: str = site_base or f"http://127.0.0.1:{port}"
    trimmed_base: str = base.rstrip("/")
    command: List[str] = [python_exe, "-m", "nsdeploy.connection.facade", "--config",
                          str(config_path), "--site-base",
                          trimmed_base,
                          "--port", str(facade_port), "--upstream", facade_upstream]
    return command


# The most text the mock LLM passes on, in a tool call's arguments or a summary.
MOCK_TEXT_LIMIT = 1200
# The most text the mock LLM puts in a search tool's query.
MOCK_QUERY_LIMIT = 200


def _sse(obj: Dict[str, Any]) -> bytes:
    line: str = f"data: {json.dumps(obj)}\n\n"
    return line.encode("utf-8")


def _last_user_text(messages: List[Dict[str, Any]]) -> str:
    m: Dict[str, Any]
    for m in reversed(messages):
        if m.get("role") == "user":
            c: Any = m.get("content")
            return c if isinstance(c, str) else json.dumps(c)
    return ""


def _called_tool_names(messages: List[Dict[str, Any]]) -> set:
    return {m.get("name") for m in messages if m.get("role") == "tool" and m.get("name")}


def _responses_text(content: Any) -> str:
    """The text of a Responses API message content: a string, or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""


def _responses_to_chat(body: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    A Responses API request's input and tools, in the chat-completions shape the mock
    router reads: messages with a "tool" role for each function result, named after
    the call it answers, and tools as {"function": {...}}.
    """
    raw_input = body.get("input", [])
    if isinstance(raw_input, str):
        items = [{"type": "message", "role": "user", "content": raw_input}]
    else:
        items = raw_input or []
    names_by_call: Dict[str, str] = {}
    messages: List[Dict[str, Any]] = []
    raw_content: Any = None
    content: str = ""
    call_id: str = ""
    tool_name: str = ""
    for item in items:
        kind = item.get("type", "message")
        if kind == "message":
            raw_content = item.get("content")
            content = _responses_text(raw_content)
            messages.append({"role": item.get("role"), "content": content})
        elif kind == "function_call":
            call_id = item.get("call_id", "")
            names_by_call[call_id] = item.get("name", "")
            messages.append({"role": "assistant", "tool_calls": [{"function": {"name": item.get("name")}}]})
        elif kind == "function_call_output":
            call_id = item.get("call_id", "")
            tool_name = names_by_call.get(call_id, "")
            messages.append({"role": "tool", "name": tool_name,
                             "content": item.get("output", "")})
    tools = [{"function": {"name": t.get("name"), "parameters": t.get("parameters", {})}}
             for t in body.get("tools", []) or [] if t.get("type") == "function"]
    return messages, tools


# pylint: disable-next=too-many-arguments,too-many-positional-arguments,too-many-statements  # closure-based handler
def make_handler(site_dir: Path, upstream: str, runtime_dir: Path, ext_mcps: List[str],
                 facade_mcp: Optional[str] = None,
                 commerce: Optional[CommerceSite] = None, ts_package: bool = True) -> Type[BaseHTTPRequestHandler]:
    """
    Build the HTTP request handler class for the deployed site origin.

    :param site_dir: Directory holding the generated site files.
    :param upstream: OpenAI-compatible upstream base URL for the BYOK proxy.
    :param runtime_dir: Directory holding the neuro-san-web browser runtime.
    :param ext_mcps: External MCP server URLs proxied under /ext-mcp/<i>/mcp.
    :param facade_mcp: URL of the public MCP facade proxied under /mcp.
    :param commerce: Optional commerce service that handles /commerce requests.
    :param ts_package: Whether /runtime/index.js serves the runtime on the neuro-san TS package.
    :return: A BaseHTTPRequestHandler subclass bound to these settings.
    """
    ext_mcp_re: re.Pattern[str] = re.compile(r"^/ext-mcp/(\d+)/mcp$")
    facade_mcp = facade_mcp or ""
    link_lock: threading.Lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        """
        Serve the static site and runtime, the mock LLM router, the BYOK proxy and the MCP proxies.
        """
        protocol_version: str = "HTTP/1.1"

        def log_message(self, *a: Any) -> None:  # quiet
            pass

        def _cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id, X-Nsdeploy-LLM-Route")

        def do_OPTIONS(self) -> None:  # pylint: disable=invalid-name  # BaseHTTPRequestHandler naming
            """
            Answer a CORS preflight request.
            """
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        # pylint: disable-next=inconsistent-return-statements  # mixed returns kept to preserve behavior
        def do_POST(self) -> None:  # pylint: disable=invalid-name,too-many-return-statements  # flat route table
            """
            Route a POST request to commerce, the LLM endpoints, the link store or an MCP proxy.

            :return: The result of the route handler.
            """
            path_parts: List[str] = self.path.split("?")
            path: str = path_parts[0]
            if commerce and (path == "/commerce" or path.startswith("/commerce/")):
                return commerce.handle(self)
            content_length: Union[str, int] = self.headers.get("Content-Length", 0)
            length: int = int(content_length or 0)
            raw: bytes = self.rfile.read(length) if length else b""
            if path == "/v1/chat/completions":
                return self._mock_router(raw)
            if path == "/v1/responses":
                return self._mock_responses(raw)
            prefix_length: int = 0
            endpoint: str = ""
            if path in ("/byok/v1/chat/completions", "/byok/v1/responses"):
                prefix_length = len("/byok/v1")
                endpoint = path[prefix_length:]
                return self._byok_proxy(raw, endpoint)
            if path == "/_nsdeploy/links":
                return self._save_link(raw)
            if path == "/mcp" and facade_mcp:
                return self._mcp_proxy(facade_mcp, raw, "public facade", "POST")
            m: Optional[re.Match[str]] = ext_mcp_re.match(path)
            index_text: str = ""
            index: int = 0
            if m:
                index_text = m.group(1)
                index = int(index_text)
                return self._ext_mcp_proxy(index, raw, "POST")
            self._send(404, b"not found", "text/plain")

        # pylint: disable-next=inconsistent-return-statements  # mixed returns kept to preserve behavior
        def do_DELETE(self) -> None:  # pylint: disable=invalid-name  # BaseHTTPRequestHandler naming
            """
            Route a DELETE request to an MCP proxy to end its session.

            :return: The result of the route handler.
            """
            path_parts: List[str] = self.path.split("?")
            path: str = path_parts[0]
            if path == "/mcp" and facade_mcp:
                return self._mcp_proxy(facade_mcp, b"", "public facade", "DELETE")
            m: Optional[re.Match[str]] = ext_mcp_re.match(path)
            index_text: str = ""
            index: int = 0
            if m:
                index_text = m.group(1)
                index = int(index_text)
                return self._ext_mcp_proxy(index, b"", "DELETE")
            self._send(404, b"not found", "text/plain")

        # pylint: disable-next=too-many-locals  # one typed local per step of the link update
        def _save_link(self, raw: bytes) -> None:
            """Persist one outbound demo link on this site; no shared registry."""
            result_text: str = ""
            try:
                body: Dict[str, Any] = json.loads(raw or b"{}")
                network: Any = body.get("network", "")
                reference: Any = body.get("reference", "")
                raw_target: Any = body.get("target", "")
                target: str = raw_target.rstrip("/")
                parsed: urllib.parse.ParseResult = urllib.parse.urlparse(target)
                # pylint: disable-next=too-many-boolean-expressions  # flat validation list
                if (not isinstance(network, str) or not isinstance(reference, str)
                        or not network or not reference or len(reference) > 200
                        or parsed.scheme not in ("http", "https") or not parsed.netloc):
                    raise ValueError("network, reference, and an http(s) target are required")

                config_path: Path = site_dir / f"{network}.network.json"
                if not config_path.is_file():
                    return self._send(404, b'{"error":"unknown network"}', "application/json")
                config_text: str = config_path.read_text(encoding="utf-8")
                config: Dict[str, Any] = json.loads(config_text)
                link_slots: Optional[Dict[str, Any]] = config.get("link_slots", {})
                if reference not in (link_slots or {}):
                    return self._send(404, b'{"error":"unknown link slot"}', "application/json")

                links_path: Path = site_dir / "links.json"
                links_text: str = ""
                networks: Dict[str, Any] = {}
                network_links: Dict[str, Any] = {}
                doc_text: str = ""
                with link_lock:
                    try:
                        links_text = links_path.read_text(encoding="utf-8")
                        doc: Dict[str, Any] = json.loads(links_text)
                    except (OSError, ValueError):
                        doc = {"version": 1, "networks": {}}
                    networks = doc.setdefault("networks", {})
                    network_links = networks.setdefault(network, {})
                    network_links[reference] = target
                    temp_path: Path = site_dir / ".links.json.tmp"
                    doc_text = json.dumps(doc, indent=2)
                    temp_path.write_text(doc_text, encoding="utf-8")
                    temp_path.replace(links_path)
                result_text = json.dumps({"linked": reference, "target": target})
                result: bytes = result_text.encode("utf-8")
                return self._send(200, result, "application/json")
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                result_text = json.dumps({"error": str(exc)})
                result = result_text.encode("utf-8")
                return self._send(400, result, "application/json")

        # --- deterministic, name-agnostic mock LLM router (no key needed) ---------
        def _mock_router(self, raw: bytes) -> None:  # pylint: disable=too-many-locals
            try:
                body: Dict[str, Any] = json.loads(raw or b"{}")
            # pylint: disable-next=broad-exception-caught  # the mock answers any malformed body as empty
            except Exception:
                body = {}
            body_messages: Optional[List[Dict[str, Any]]] = body.get("messages", [])
            body_tools: Optional[List[Dict[str, Any]]] = body.get("tools", [])
            call, summary = self._mock_decision(body_messages or [], body_tools or [])
            tool_call: Optional[Dict[str, Any]] = None
            if call:
                name, arguments = call
                tool_call = {"index": 0, "id": f"call_{name}", "type": "function",
                             "function": {"name": name, "arguments": arguments}}

            self.send_response(200)
            self._cors()
            self.send_header("X-Nsdeploy-LLM-Route", "mock")
            completion_text: str = ""
            payload_length: int = 0
            if not body.get("stream"):
                # A non-streaming request gets one chat.completion, as OpenAI answers it.
                # The neuro-san agent loop asks this way whenever a network's llm_config
                # does not turn streaming on.
                message: Dict[str, Any] = {"role": "assistant", "content": None if tool_call else summary}
                if tool_call:
                    message["tool_calls"] = [{k: v for k, v in tool_call.items() if k != "index"}]
                completion_text = json.dumps({
                    # Unique per completion, as OpenAI's are. LangChain uses it as the message
                    # id, and LangGraph replaces a message whose id it has already seen.
                    "id": f"chatcmpl-neuro-san-mock-{uuid.uuid4().hex}", "object": "chat.completion",
                    "model": "neuro-san-mock",
                    "choices": [{"index": 0, "message": message,
                                 "finish_reason": "tool_calls" if tool_call else "stop"}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                })
                payload = completion_text.encode("utf-8")
                self.send_header("Content-Type", "application/json")
                payload_length = len(payload)
                self.send_header("Content-Length", str(payload_length))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            # No Content-Length: signal end-of-stream by closing the connection so the
            # browser's SSE reader gets `done` (mirrors res.end() in the Node demo).
            self.send_header("Connection", "close")
            self.close_connection: bool = True  # pylint: disable=attribute-defined-outside-init  # base-class attribute
            self.end_headers()
            sse_chunk: bytes = b""
            pieces: List[str] = []
            if tool_call:
                delta: Dict[str, Any] = {"role": "assistant", "tool_calls": [tool_call]}
                sse_chunk = _sse({"choices": [{"index": 0, "delta": delta}]})
                self.wfile.write(sse_chunk)
                sse_chunk = _sse({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
                self.wfile.write(sse_chunk)
            else:
                pieces = summary.split(" ")
                for i, piece in enumerate(pieces):
                    # The first delta carries the role, as OpenAI's stream does. The
                    # neuro-san agent loop drops streamed content that never names one.
                    delta = {"role": "assistant", "content": piece + " "} if i == 0 else {"content": piece + " "}
                    sse_chunk = _sse({"model": "neuro-san-mock",
                                      "choices": [{"index": 0, "delta": delta}]})
                    self.wfile.write(sse_chunk)
                sse_chunk = _sse({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                self.wfile.write(sse_chunk)
            self.wfile.write(b"data: [DONE]\n\n")

        def _mock_decision(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]):
            """
            What the mock LLM does next, whichever API asked: call the first tool it
            hasn't called yet, with the user's request as its arguments, or once every
            tool has answered, summarize what they returned. Returns
            ((tool name, arguments JSON) or None, summary text).
            """
            available = [t.get("function", {}).get("name") for t in tools if t.get("function")]
            called = _called_tool_names(messages)
            uncalled = [n for n in available if n not in called]
            # Capped like the summary: each agent's request quotes the one before it,
            # so passing it on whole would double its size at every hop of a deep
            # chain of networks, where a real model writes a short request instead.
            user_text: str = _last_user_text(messages)
            text: str = user_text[:MOCK_TEXT_LIMIT]
            if not uncalled:
                return None, self._summarize(messages)
            name = uncalled[0]
            schema = next((t["function"].get("parameters", {}) for t in tools
                           if t.get("function", {}).get("name") == name), {})
            args: Dict[str, Any] = {}
            required: Optional[List[str]] = schema.get("required")
            for p in (required or []):
                args[p] = text
            for common in ("request", "inquiry", "search_terms", "query", "input"):
                args.setdefault(common, text)
            # A real model sends a search tool a short phrase. Some reject anything
            # longer, like You.com's search, which stops at 400 characters.
            for search in ("search_terms", "query"):
                args[search] = args[search][:MOCK_QUERY_LIMIT]
            return (name, json.dumps(args)), ""

        # pylint: disable-next=too-many-locals,too-many-statements  # one typed local per step of the response
        def _mock_responses(self, raw: bytes):
            """
            The mock LLM on OpenAI's Responses API, which neuro-san uses for OpenAI
            models by default ("use_responses_api" in its llm info). Same decisions as
            _mock_router, answered as a response object, or streamed as the response.*
            events OpenAI sends.
            """
            try:
                body = json.loads(raw or b"{}")
            # Malformed JSON or bytes that aren't UTF-8; the mock answers either as an empty request.
            except ValueError:
                body = {}
            messages, tools = _responses_to_chat(body)
            call, summary = self._mock_decision(messages, tools)
            if call:
                item: Dict[str, Any] = {"type": "function_call", "id": f"fc_{uuid.uuid4().hex}", "status": "completed",
                                        "call_id": f"call_{call[0]}", "name": call[0], "arguments": call[1]}
            else:
                item = {"type": "message", "id": f"msg_{uuid.uuid4().hex}", "status": "completed", "role": "assistant",
                        "content": [{"type": "output_text", "text": summary, "annotations": []}]}
            now: float = time.time()
            created_at: int = int(now)
            response: Dict[str, Any] = {
                "id": f"resp_neuro_san_mock_{uuid.uuid4().hex}", "object": "response",
                "created_at": created_at, "status": "completed",
                "model": "neuro-san-mock", "output": [item],
                "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            }

            self.send_response(200)
            self._cors()
            self.send_header("X-Nsdeploy-LLM-Route", "mock")
            response_text: str = ""
            payload_length: int = 0
            if not body.get("stream"):
                response_text = json.dumps(response)
                payload = response_text.encode("utf-8")
                self.send_header("Content-Type", "application/json")
                payload_length = len(payload)
                self.send_header("Content-Length", str(payload_length))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.close_connection = True  # pylint: disable=attribute-defined-outside-init  # base-class attribute
            self.end_headers()
            numbers: range = range(1_000_000)
            sequence: Iterator[int] = iter(numbers)

            def event(kind: str, **fields):
                number: int = next(sequence)
                data = json.dumps({"type": kind, "sequence_number": number, **fields})
                frame: str = f"event: {kind}\ndata: {data}\n\n"
                encoded: bytes = frame.encode("utf-8")
                self.wfile.write(encoded)

            event("response.created", response={**response, "status": "in_progress", "output": []})
            pieces: List[str] = []
            if call:
                event("response.output_item.added", output_index=0,
                      item={**item, "status": "in_progress", "arguments": ""})
                event("response.function_call_arguments.delta", item_id=item["id"], output_index=0,
                      delta=item["arguments"])
                event("response.function_call_arguments.done", item_id=item["id"], output_index=0,
                      arguments=item["arguments"])
            else:
                event("response.output_item.added", output_index=0,
                      item={**item, "status": "in_progress", "content": []})
                part = {"type": "output_text", "text": "", "annotations": []}
                event("response.content_part.added", item_id=item["id"], output_index=0, content_index=0, part=part)
                pieces = summary.split(" ")
                for i, piece in enumerate(pieces):
                    event("response.output_text.delta", item_id=item["id"], output_index=0, content_index=0,
                          delta=piece if i == 0 else " " + piece)
                event("response.output_text.done", item_id=item["id"], output_index=0, content_index=0, text=summary)
                event("response.content_part.done", item_id=item["id"], output_index=0, content_index=0,
                      part={**part, "text": summary})
            event("response.output_item.done", output_index=0, item=item)
            event("response.completed", response=response)

        def _summarize(self, messages: List[Dict[str, Any]]) -> str:
            results: List[Any] = [m.get("content", "") for m in messages if m.get("role") == "tool"]
            if not results:
                return "(mock) I have no grounded tool output to summarize for this request."
            all_text: str = " ".join(str(r) for r in results)
            joined: str = all_text[:MOCK_TEXT_LIMIT]
            return "(mock summary) Based on the tools I consulted: " + joined

        # --- BYOK CORS pass-through proxy to a real OpenAI-compatible upstream ----
        def _byok_proxy(self, raw: bytes, endpoint: str) -> None:
            """Pass one request on to the upstream's endpoint, e.g. /chat/completions or /responses."""
            auth: str = self.headers.get("Authorization", "")
            req: urllib.request.Request = urllib.request.Request(
                f"{upstream}{endpoint}", data=raw, method="POST",
                headers={"Content-Type": "application/json", "Authorization": auth, "Accept": "text/event-stream"},
            )
            detail_length: int = 0
            try:
                # pylint: disable-next=consider-using-with  # streamed below for the rest of the request
                up: http.client.HTTPResponse = urllib.request.urlopen(req, timeout=UPSTREAM_REQUEST_TIMEOUT_SECONDS)
            except urllib.error.HTTPError as e:
                detail: bytes = e.read()
                self.send_response(e.code)
                self._cors()
                self.send_header("Content-Type", "application/json")
                detail_length = len(detail)
                self.send_header("Content-Length", str(detail_length))
                self.end_headers()
                self.wfile.write(detail)
                return
            self.send_response(200)
            self._cors()
            content_type: str = up.headers.get("Content-Type", "text/event-stream")
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            route: str = up.headers.get("X-Nsdeploy-LLM-Route", "byok")
            self.send_header(
                "X-Nsdeploy-LLM-Route",
                route,
            )
            self.send_header("Connection", "close")
            self.close_connection = True  # pylint: disable=attribute-defined-outside-init  # base-class attribute
            self.end_headers()
            while True:
                chunk: bytes = up.read(2048)
                if not chunk:
                    break
                self.wfile.write(chunk)

        # --- same-origin proxies to external MCP servers --------------------------
        def _ext_mcp_proxy(self, index: int, raw: bytes, method: str) -> None:
            if index < 0 or index >= len(ext_mcps):
                return self._send(404, b"unknown external MCP", "text/plain")
            return self._mcp_proxy(ext_mcps[index], raw, "external", method)

        # pylint: disable-next=too-many-locals,too-many-branches,too-many-statements  # header forwarding plus streaming
        def _mcp_proxy(self, target: str, raw: bytes, kind: str, method: str) -> None:
            # Forward the MCP/JSON-RPC request + the headers the protocol needs.
            fwd: Dict[str, str]
            fwd = {"Accept": self.headers.get("Accept", "application/json, text/event-stream"),
                   "MCP-Protocol-Version": self.headers.get("MCP-Protocol-Version", "2025-06-18"),
                   # urllib's default Python-urllib/* user agent is blocked by
                   # some Cloudflare-protected MCP providers (for example
                   # api.you.com returns 1010). Forward the browser UA so the
                   # same-origin proxy represents the browser-initiated request.
                   "User-Agent": self.headers.get(
                       "User-Agent",
                       "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36",
                   )}
            if method == "POST":
                fwd["Content-Type"] = "application/json"
            sid: Optional[str] = self.headers.get("Mcp-Session-Id")
            if sid:
                fwd["Mcp-Session-Id"] = sid
            last_event_id: Optional[str] = self.headers.get("Last-Event-ID")
            if last_event_id:
                fwd["Last-Event-ID"] = last_event_id
            if kind == "public facade":
                header: str
                for header in (BYOK_AUTH_HEADER, BYOK_MODEL_HEADER):
                    value: Optional[str] = self.headers.get(header)
                    if value:
                        fwd[header] = value
            error_type: str = ""
            msg_text: str = ""
            try:
                request: urllib.request.Request = urllib.request.Request(
                    target, data=raw if raw else None, method=method, headers=fwd)
                # pylint: disable-next=consider-using-with  # streamed below and closed in the finally block
                up: http.client.HTTPResponse = urllib.request.urlopen(request, timeout=MCP_PROXY_TIMEOUT_SECONDS)
            except urllib.error.HTTPError as e:
                detail: bytes = e.read()
                error_type = e.headers.get("Content-Type", "application/json")
                self._send(e.code, detail, error_type)
                return
            # pylint: disable-next=broad-exception-caught  # network/DNS/timeout; reported as an MCP-readable error
            except Exception as e:
                msg: bytes
                msg_text = json.dumps({"jsonrpc": "2.0", "error": {"code": -32000,
                                       "message": f"{kind} MCP unreachable: {e}"}})
                msg = msg_text.encode("utf-8")
                self._send(502, msg, "application/json")
                return
            self.send_response(up.status)
            self._cors()
            content_type: str = up.headers.get("Content-Type", "application/json")
            self.send_header("Content-Type", content_type)
            up_sid: Optional[str] = up.headers.get("Mcp-Session-Id")
            if up_sid:
                self.send_header("Mcp-Session-Id", up_sid)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.close_connection = True  # pylint: disable=attribute-defined-outside-init  # base-class attribute
            self.end_headers()
            try:
                while True:
                    chunk: bytes = up.read(2048)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except BrokenPipeError:
                # The MCP client may cancel a long-lived GET stream after its
                # session has completed. The upstream session is still valid.
                pass
            finally:
                up.close()

        # --- static files: /runtime/* from the runtime, else from the site -------
        # pylint: disable-next=inconsistent-return-statements,too-many-locals  # mixed returns; typed step locals
        def do_GET(self) -> None:  # pylint: disable=invalid-name,too-many-return-statements  # flat route table
            """
            Route a GET request to commerce, an MCP proxy, the model catalog or a static file.

            :return: The result of the route handler.
            """
            path_parts: List[str] = self.path.split("?")
            path: str = path_parts[0]
            if commerce and (path == "/commerce" or path.startswith("/commerce/")):
                return commerce.handle(self)
            if path == "/mcp" and facade_mcp:
                return self._mcp_proxy(facade_mcp, b"", "public facade", "GET")
            m: Optional[re.Match[str]] = ext_mcp_re.match(path)
            index_text: str = ""
            index: int = 0
            if m:
                index_text = m.group(1)
                index = int(index_text)
                return self._ext_mcp_proxy(index, b"", "GET")
            if path == "/byok/v1/models":
                return self._byok_models_proxy()
            if path == "/":
                path = "/index.html"
            # A redirect rather than serving the file under the old path, so the browser
            # resolves the TS package runtime's own imports from its folder.
            if ts_package and path == "/runtime/index.js":
                return self._send(302, b"", "text/plain", {
                    "Location": f"/runtime/{TS_PACKAGE_DIR}/index.js", "Cache-Control": "no-store"})
            file_path: Path
            base_dir: Path
            prefix_length: int = 0
            relative: str = ""
            if path.startswith("/runtime/"):
                base_dir = runtime_dir
                prefix_length = len("/runtime/")
                relative = path[prefix_length:]
                file_path = runtime_dir / relative
            else:
                base_dir = site_dir
                relative = path.lstrip("/")
                file_path = site_dir / relative
            # An absolute path after /runtime/ replaces the base directory, and a symlink can point anywhere,
            # so serve a file only when its resolved path is inside the resolved base directory.
            real_path: Path = file_path
            real_base: Path = base_dir
            inside: bool = False
            try:
                real_path = file_path.resolve()
                real_base = base_dir.resolve()
                inside = real_path.is_relative_to(real_base)
            except (OSError, RuntimeError, ValueError) as exc:
                # A symlink loop or a NUL byte in the request cannot be resolved; treat it as a missing file.
                Launcher.LOGGER.warning("Cannot resolve static path %r: %r", path, exc)
            encoded_path: bytes = b""
            not_found: bytes = b""
            if ".." in path or not inside or not real_path.is_file():
                encoded_path = path.encode()
                not_found = b"404 " + encoded_path
                return self._send(404, not_found, "text/plain", cors=False)
            data: bytes = real_path.read_bytes()
            extra: Dict[str, str] = {}
            if path == "/runtime/sandbox-worker.js":
                extra["Content-Security-Policy"] = WORKER_CSP
            public_data: bool = path in ("/agent-manifest.json", "/links.json", "/agent-mcp.json",
                                         "/.well-known/nsdeploy.json", "/.well-known/nsdeploy-agent.json") or (
                                             path.count("/") == 1 and path.endswith(".network.json"))
            content_type: str = MIME.get(file_path.suffix, "application/octet-stream")
            self._send(200, data, content_type, extra, cors=public_data)

        def _byok_models_proxy(self) -> None:
            """Expose the active upstream catalog for browser-side model validation."""
            auth: str = self.headers.get("Authorization", "")
            req: urllib.request.Request = urllib.request.Request(
                f"{upstream}/models", method="GET",
                headers={"Authorization": auth, "Accept": "application/json"},
            )
            content_type: str = ""
            error_text: str = ""
            try:
                # pylint: disable-next=consider-using-with  # response lifetime kept as-is to preserve behavior
                up: http.client.HTTPResponse = urllib.request.urlopen(req, timeout=MODEL_CATALOG_TIMEOUT_SECONDS)
                detail: bytes = up.read()
                content_type = up.headers.get("Content-Type", "application/json")
                return self._send(
                    up.status, detail,
                    content_type,
                )
            except urllib.error.HTTPError as exc:
                detail = exc.read()
                content_type = exc.headers.get("Content-Type", "application/json")
                return self._send(
                    exc.code, detail,
                    content_type,
                )
            # pylint: disable-next=broad-exception-caught  # any catalog failure is reported to the browser as 502
            except Exception as exc:
                error_text = json.dumps({"error": f"model catalog unavailable: {exc}"})
                detail = error_text.encode("utf-8")
                return self._send(502, detail, "application/json")

        def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None, *,
                  cors: bool = True) -> None:
            self.send_response(code)
            if cors:
                self._cors()
            self.send_header("Content-Type", ctype)
            body_length: int = len(body)
            self.send_header("Content-Length", str(body_length))
            k: str
            v: str
            headers: Dict[str, str] = extra or {}
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _free_tcp_port() -> int:
    sock: socket.socket
    address: Tuple[str, int] = ("", 0)
    bound_port: Any = None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        address = sock.getsockname()
        bound_port = address[1]
        return int(bound_port)


def _wait_for_listener(proc: subprocess.Popen, port: int, timeout: float = 15.0) -> None:
    start: float = time.monotonic()
    deadline: float = start + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"MCP subprocess exited with status {proc.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"MCP subprocess did not listen on port {port} within {timeout:g}s")


def _stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


class Launcher:
    """
    Serves a generated site on loopback, with its public MCP facade.

    `serve` is the entry point. It starts the subprocesses, serves until interrupted,
    and then stops every subprocess it started.
    """

    # Named after the module, so logging configuration that names the module still applies.
    LOGGER: logging.Logger = logging.getLogger(__name__)

    @staticmethod
    # A top-level entry point wiring every server.
    # pylint: disable-next=too-many-arguments,too-many-locals,too-many-statements
    def serve(site_dir: Path, plan: DeploymentPlan, *, port: int = 8080,
              site_base: Optional[str] = None,
              upstream: str = "https://api.openai.com/v1", python_exe: Optional[str] = None,
              runtime_dir: Optional[Path] = None, ext_mcps: Optional[List[str]] = None,
              facade_upstream: Optional[str] = None, mock_llm: bool = False, ts_package: bool = True) -> None:
        """
        Start the public facade, then serve the site until interrupted.

        :param site_dir: Directory holding the generated site files.
        :param plan: The resolved deployment plan.
        :param port: Loopback port the site origin listens on.
        :param site_base: Public base URL of the site, when it differs from the loopback address.
        :param upstream: OpenAI-compatible upstream base URL for the BYOK proxy.
        :param python_exe: Python interpreter for subprocesses; defaults to the current one.
        :param runtime_dir: Directory holding the neuro-san-web browser runtime.
        :param ext_mcps: External MCP server URLs to proxy.
        :param facade_upstream: OpenAI-compatible upstream for the public MCP facade.
        :param mock_llm: Whether the site defaults to the mock LLM router.
        :param ts_package: Whether the site runs on the runtime on the neuro-san TS package.
        """
        python_exe = python_exe or sys.executable
        runtime_dir = runtime_dir or DEFAULT_RUNTIME_DIR
        generated = runtime_dir / TS_PACKAGE_DIR / "generated"
        if ts_package and not (generated / "browser" / "neuro-san.mjs").is_file():
            raise SystemExit(f"error: the browser runtime is not built ({generated} is missing). "
                             "Run `npm install && npm run build` in runtime-build/ first.")
        ext_mcps = ext_mcps or []
        facade_proc: Optional[subprocess.Popen] = None
        try:
            facade_port: int = _free_tcp_port()
            facade_upstream = facade_upstream or os.environ.get("NSDEPLOY_FACADE_UPSTREAM") or upstream
            module_path: Path = Path(__file__)
            resolved_module: Path = module_path.resolve()
            repo_path: Path = resolved_module.parents[2]
            repo_root: str = str(repo_path)
            # The facade runs the network for MCP callers with *their* BYOK credentials, so it
            # must not even be able to see the host's provider credentials.
            env: Dict[str, str] = scrubbed_env(os.environ)
            python_path: str = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = os.pathsep.join([repo_root, python_path])
            command: List[str] = _facade_command(python_exe, site_dir, plan, port, facade_port, facade_upstream,
                                                 site_base)
            # pylint: disable-next=consider-using-with  # stopped in the finally block below
            facade_proc = subprocess.Popen(
                command,
                env=env, cwd=repo_root,
            )
            _wait_for_listener(facade_proc, facade_port)
            commerce: Optional[CommerceSite] = from_plan(plan, site_dir, site_base or f"http://127.0.0.1:{port}")
            handler: Type[BaseHTTPRequestHandler] = make_handler(site_dir, upstream, runtime_dir, ext_mcps,
                                                                 f"http://127.0.0.1:{facade_port}/mcp", commerce,
                                                                 ts_package)
            httpd: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", port), handler)
            base: str = site_base or f"http://127.0.0.1:{port}"
            trimmed_base: str = base.rstrip("/")
            url: str = trimmed_base + "/"
            print(f"\n🌐  {plan.network_name} is live:  {url}")
            if site_base:
                print(f"    Loopback backend: 127.0.0.1:{port}")
            print(f"    Runtime: {'neuro-san TS package' if ts_package else 'original (--use-ts-package false)'}")
            llm_default: str = "mock /v1 (developer mode)" if mock_llm else "BYOK /byok/v1 (API key required)"
            print(f"    LLM default: {llm_default}  ·  BYOK upstream → {upstream}")
            print(f"    Public MCP facade: /mcp  →  127.0.0.1:{facade_port}  ·  LLM: caller BYOK → {facade_upstream}"
                  f"  ·  steward: {plan.network_name}_private_steward.hocon")
            i: int
            target: str
            for i, target in enumerate(ext_mcps):
                print(f"    External MCP (proxied): /ext-mcp/{i}/mcp  →  {target}")
            pending_links: List[str] = []
            if plan.link_slots:
                pending_links = plan.pending_links()
                pending: int = len(pending_links)
                print(f"    Linker: {pending} pending agent-network link(s); outbound bindings stay on this site")
            print("    Ctrl-C to stop.\n")
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                httpd.server_close()
        finally:
            if facade_proc is not None:
                _stop_process(facade_proc)
