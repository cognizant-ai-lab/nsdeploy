"""
Resolve a neuro-san(-studio) agent-network HOCON into a flat, dependency-checked
deployment plan.

This is the first stage of `nsdeploy`. It:
  * fully resolves the HOCON (includes + ${...} substitutions) with pyhocon, using
    the studio root as the include base — so `include "registries/aaosa.hocon"` and
    `${aaosa_call}` resolve exactly as they would when neuro-san loads it;
  * classifies every entry in `tools` (LLM agent / coded tool / toolbox tool /
    MCP-URL / sub-agent reference);
  * ignores Python coded tools (`class` and `toolbox` entries) with a warning, because
    nsdeploy does not run them;
  * flags `demo_mode` agents (fabricate responses — not grounded);
  * classifies URL tools as external MCP servers or public agent networks;
  * flags missing includes.

Nothing here depends on a running neuro-san SERVER; pyhocon is a build-time library
only, and the produced plan/config is plain data the browser runtime consumes.
"""
from __future__ import annotations

import copy
import io
import logging
import posixpath
import re
from contextlib import redirect_stderr
from pathlib import Path
from typing import Any
from typing import Dict
from typing import ItemsView
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import ParseResult
from urllib.parse import urlparse

from pyhocon import ConfigFactory
from pyhocon import ConfigTree

from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.interfaces.dependency_layout import DependencyLayout
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace

# Substring that marks an agent as running in non-grounded "demo mode" (it is told
# to fabricate realistic-looking answers). Matches the studio's demo_mode template.
DEMO_MODE_MARKER: str = "part of a demo system"

# `include "path"` / `include required("path")` / `include url("path")`
_INCLUDE_RE: re.Pattern[str] = re.compile(r'include\s+(?:required\s*\(\s*|url\s*\(\s*)?["\']([^"\']+)["\']')

# Server-side Neuro-SAN adapters that are intentionally unnecessary in the
# browser runtime. Peer agents are exposed directly as tools by name.
BROWSER_OMITTED_TOOLS: set[str] = {"call_agent"}

logger: logging.Logger = logging.getLogger(__name__)


def _prefetch_includes(text: str, workspace: DependencyWorkspace, missing: List[str], seen: set,
                       parent_dir: str = "") -> None:
    """Recursively materialize every `include`d file into the workspace's include
    base so pyhocon can resolve them locally.

    Top-level includes are root-relative (neuro-san resolves them against the repo
    root). pyhocon, however, resolves an include *nested* inside an included file
    against that file's own directory: `include "developer_llm_config.hocon"` inside
    `config/llm_config.hocon` is looked up as `config/developer_llm_config.hocon`.
    So nested includes are materialized at the parent-relative path pyhocon will
    look for first, falling back to the root-relative path.
    """
    rel: str
    for rel in _INCLUDE_RE.findall(text):
        if rel.startswith(("http://", "https://")):
            continue
        candidates: List[str] = []
        joined: str = ""
        normalized: str = ""
        if parent_dir and not rel.startswith("/"):
            joined = posixpath.join(parent_dir, rel)
            normalized = posixpath.normpath(joined)
            candidates.append(normalized)
        if rel not in candidates:
            candidates.append(rel)
        found: bool = False
        logical: str
        for logical in candidates:
            if logical in seen:
                found = True  # already attempted (and reported, if missing)
                break
            seen.add(logical)
            path: Optional[Path] = workspace.materialize(logical)
            if path is None:
                continue
            found = True
            child_text: str = path.read_text(encoding="utf-8")
            child_dir: str = posixpath.dirname(logical)
            _prefetch_includes(child_text, workspace, missing, seen, parent_dir=child_dir)
            break
        if not found:
            missing.append(f"Cannot include file {rel} (not found in {workspace.identity()}).")


def resolve_hocon(hocon_path: Path, workspace: DependencyWorkspace) -> tuple[Dict[str, Any], List[str]]:
    """Parse + fully resolve a HOCON, with includes materialized by `workspace` (over
    a local checkout or the GitHub repo) into its include base.

    Returns (config_dict, missing_includes). Missing includes are non-fatal (e.g. an
    absent llm_config.hocon just means the runtime falls back to its default model).
    """
    content: str = hocon_path.read_text(encoding="utf-8")
    return _parse_hocon_content(content, workspace)


def _parse_hocon_content(content: str, workspace: DependencyWorkspace) -> tuple[Dict[str, Any], List[str]]:
    """Parse HOCON text against the workspace's include base."""
    missing: List[str] = []
    _prefetch_includes(content, workspace, missing, set())
    captured: List[str] = []

    class _IncludeCapture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            msg: str = record.getMessage()
            if "Cannot include file" in msg or "does not exist" in msg.lower():
                captured.append(msg)

    handler: _IncludeCapture = _IncludeCapture()
    pyhocon_logger: logging.Logger = logging.getLogger("pyhocon.config_parser")
    pyhocon_logger.addHandler(handler)
    sink: io.StringIO
    include_base: Path
    basedir: str = ""
    try:
        sink = io.StringIO()
        with redirect_stderr(sink):
            include_base = workspace.include_base()
            basedir = str(include_base)
            cfg: ConfigTree = ConfigFactory.parse_string(content, basedir=basedir)
    finally:
        pyhocon_logger.removeHandler(handler)
    missing.extend(m for m in captured if m not in missing)
    has_plain: bool = hasattr(cfg, "as_plain_ordered_dict")
    config: Dict[str, Any] = cfg.as_plain_ordered_dict() if has_plain else dict(cfg)
    return config, missing


def _network_ref_to_rel_path(ref: Any) -> Optional[str]:
    """Map /industry/foo to registries/industry/foo.hocon."""
    if not isinstance(ref, str) or not ref.startswith("/"):
        return None
    logical: str = ref.strip("/")
    if not logical:
        return None
    if not logical.endswith(".hocon"):
        logical += ".hocon"
    if not logical.startswith(f"{DependencyLayout.REGISTRIES}/"):
        logical = f"{DependencyLayout.REGISTRIES}/{logical}"
    return logical


def _agent_prefix(ref: str) -> str:
    stem: str = ref.strip("/")
    if stem.endswith(".hocon"):
        stem = stem[:-6]
    replaced: str = re.sub(r"[^A-Za-z0-9_]+", "_", stem)
    trimmed: str = replaced.strip("_")
    return trimmed or "embedded"


def _is_llm_agent(entry: Dict[str, Any]) -> bool:
    return "instructions" in entry and "class" not in entry and "toolbox" not in entry


def _find_front_man(config: Dict[str, Any]) -> str:
    entry: Dict[str, Any]
    for entry in config.get("tools", []) or []:
        if _is_llm_agent(entry):
            return entry.get("name", "")
    return ""


# pylint: disable-next=too-many-statements
def expand_embedded_network_refs(config: Dict[str, Any], workspace: DependencyWorkspace,
                                 missing_includes: List[str]) -> Dict[str, str]:
    """Fetch slash-referenced registry HOCONs and inline their agents.

    Returns a mapping from the original slash ref to the generated embedded front-man
    agent name. All imported agent names are prefixed to avoid collisions.
    """
    aliases: Dict[str, str] = {}
    expanded: set[str] = set()

    def expand_ref(ref: str) -> Optional[str]:  # pylint: disable=too-many-return-statements,too-many-locals
        if ref in aliases:
            return aliases[ref]
        rel_path: Optional[str] = _network_ref_to_rel_path(ref)
        if not rel_path:
            return None
        path: Optional[Path] = workspace.materialize(rel_path)
        if not path:
            return None
        if ref in expanded:
            return aliases.get(ref)
        expanded.add(ref)

        child_config: Dict[str, Any]
        child_missing: List[str]
        child_text: str = path.read_text(encoding="utf-8")
        child_config, child_missing = _parse_hocon_content(child_text, workspace)
        missing_includes.extend(m for m in child_missing if m not in missing_includes)
        child_aliases: Dict[str, str] = expand_embedded_network_refs(child_config, workspace, missing_includes)

        child_tools: List[Dict[str, Any]] = child_config.get("tools", []) or []
        child_agents: List[Dict[str, Any]] = [copy.deepcopy(t) for t in child_tools if _is_llm_agent(t)]
        if not child_agents:
            return None

        prefix: str = _agent_prefix(ref)
        name_map: Dict[str, str]
        name_map = {a.get("name", ""): f"{prefix}__{a.get('name', '')}" for a in child_agents if a.get("name")}
        front_man: str = _find_front_man(child_config)
        if front_man not in name_map:
            return None

        agent: Dict[str, Any]
        for agent in child_agents:
            original_name: str = agent.get("name", "")
            agent["name"] = name_map.get(original_name, original_name)
            mapped_refs: List[Any] = []
            tool_ref: Any
            for tool_ref in agent.get("tools", []) or []:
                if tool_ref in name_map:
                    mapped_refs.append(name_map[tool_ref])
                elif tool_ref in child_aliases:
                    mapped_refs.append(child_aliases[tool_ref])
                else:
                    mapped_refs.append(tool_ref)
            if "tools" in agent:
                agent["tools"] = mapped_refs
            config_tools: List[Dict[str, Any]] = config.setdefault("tools", [])
            config_tools.append(agent)

        aliases[ref] = name_map[front_man]
        return aliases[ref]

    entry: Dict[str, Any]
    tools_value: Any = config.get("tools", [])
    top_tools: List[Dict[str, Any]] = tools_value or []
    tool_snapshot: List[Dict[str, Any]] = list(top_tools)
    for entry in tool_snapshot:
        if not _is_llm_agent(entry):
            continue
        mapped_refs: List[Any] = []
        ref: Any
        for ref in entry.get("tools", []) or []:
            alias: Optional[str] = expand_ref(ref) if isinstance(ref, str) and ref.startswith("/") else None
            mapped_refs.append(alias or ref)
        if "tools" in entry:
            entry["tools"] = mapped_refs
    return aliases


def _is_demo_mode(agent: Dict[str, Any]) -> bool:
    instructions_value: Any = agent.get("instructions")
    instructions: str = instructions_value or ""
    return DEMO_MODE_MARKER in instructions


def _is_demo_leaf(agent: Dict[str, Any]) -> bool:
    """A local fake-data agent that can be replaced by a same-named network."""
    return _is_llm_agent(agent) and _is_demo_mode(agent) and not (agent.get("tools") or [])


def _is_url(ref: Any) -> bool:
    return isinstance(ref, str) and (ref.startswith("http://") or ref.startswith("https://"))


def _looks_like_mcp(url: str) -> bool:
    """A URL pointing at an MCP server — by path (ignoring any query string)."""
    parsed: ParseResult = urlparse(url)
    path: str = parsed.path.lower()
    return path.endswith("/mcp") or "/mcp/" in path or path.endswith("/sse")


def _configured_links(config: Dict[str, Any]) -> Dict[str, str]:
    """Normalize optional HOCON `links` entries into ref -> remote URL."""
    links: Dict[str, str] = {}
    ref: Any
    value: Any
    links_value: Any = config.get("links", {})
    links_map: Dict[Any, Any] = links_value or {}
    for ref, value in links_map.items():
        url: Any = value
        entry: Dict[str, Any] = {}
        if not isinstance(value, str):
            entry = value or {}
            url = entry.get("url")
        if isinstance(ref, str) and isinstance(url, str) and _is_url(url):
            links[ref] = url.rstrip("/")
    return links


# pylint: disable-next=too-many-locals,too-many-branches,too-many-statements
def build_plan(config: Dict[str, Any], network_name: str, missing_includes: List[str],
               workspace: DependencyWorkspace) -> DeploymentPlan:
    """Classify the resolved config into a DeploymentPlan."""
    config = copy.deepcopy(config)
    all_missing_includes: List[str] = list(missing_includes)
    expand_embedded_network_refs(config, workspace, all_missing_includes)
    tools: List[Dict[str, Any]] = config.get("tools", []) or []
    agent_names: set[str] = {t["name"] for t in tools if "name" in t and "instructions" in t}

    plan: DeploymentPlan = DeploymentPlan(
        network_name=network_name,
        config=config,
        front_man="",
        missing_includes=all_missing_includes,
    )

    # First agent with instructions and no class/toolbox is the front-man.
    t: Dict[str, Any]
    for t in tools:
        if "instructions" in t and "class" not in t and "toolbox" not in t:
            plan.front_man = t.get("name", "")
            break

    ignored_python: set[str] = set()
    referenced_missing: set[str] = set()
    referenced_omitted: set[str] = set()
    referenced_links: Dict[str, set[str]] = {}
    external_mcp: set[str] = set()
    external_networks: set[str] = set()
    configured_links: Dict[str, str] = _configured_links(config)
    demo_leaf_names: set[str] = {
        t.get("name", "") for t in tools
        if t.get("name") and _is_demo_leaf(t)
    }
    referenced_demo_leaves: Dict[str, set[str]] = {}
    owner: Dict[str, Any]
    leaf_owners: set[str] = set()
    owner_name: str = ""
    for owner in tools:
        if not _is_llm_agent(owner):
            continue
        ref: Any
        for ref in owner.get("tools", []) or []:
            if ref in demo_leaf_names and ref != owner.get("name"):
                leaf_owners = referenced_demo_leaves.setdefault(ref, set())
                owner_name = owner.get("name", "")
                leaf_owners.add(owner_name)
    linked_names: set[str] = set(configured_links)
    demo_names: set[str] = set(referenced_demo_leaves)
    replaced_demo_leaves: set[str] = linked_names & demo_names

    def resolve_leaf(name: str, spec: Dict[str, Any]) -> None:
        """Classify a non-agent tool entry as omitted, an ignored Python coded tool, or missing."""
        if name in ignored_python or name in referenced_missing or name in referenced_omitted:
            return
        if name in BROWSER_OMITTED_TOOLS:
            referenced_omitted.add(name)
            return
        if "class" in spec or "toolbox" in spec:
            # nsdeploy does not run Python, so the tool is dropped and its callers run without it.
            ignored_python.add(name)
            source: str = f"class {spec.get('class')}" if "class" in spec else f"toolbox {spec.get('toolbox')}"
            logger.warning("Ignoring Python coded tool %s (%s): Python coded tools are not supported", name, source)
            return
        referenced_missing.add(name)

    specs_by_name: Dict[str, Dict[str, Any]] = {t["name"]: t for t in tools if "name" in t}

    for t in tools:
        name: str = t.get("name", "")
        if "instructions" in t and "class" not in t and "toolbox" not in t:
            if name in replaced_demo_leaves:
                continue
            plan.agents.append(t)
            if _is_demo_mode(t):
                plan.demo_mode_agents.append(name)
        elif "toolbox" in t or "class" in t:
            resolve_leaf(name, t)

    # Walk agent tool references to catch URL/MCP refs and references to leaves.
    agent: Dict[str, Any]
    is_mcp: bool = False
    url_targets: set[str] = set()
    link_callers: set[str] = set()
    caller_name: str = ""
    for agent in plan.agents:
        for ref in agent.get("tools", []) or []:
            if _is_url(ref):
                is_mcp = _looks_like_mcp(ref)
                url_targets = external_mcp if is_mcp else external_networks
                url_targets.add(ref)
            elif ref in referenced_demo_leaves:
                link_callers = referenced_links.setdefault(ref, set())
                caller_name = agent.get("name", "")
                link_callers.add(caller_name)
            elif ref in agent_names:
                continue  # sub-agent
            elif ref in specs_by_name:
                resolve_leaf(ref, specs_by_name[ref])
            else:
                # Undefined names are intentional, linkable agent-network slots.
                if isinstance(ref, str):
                    link_callers = referenced_links.setdefault(ref, set())
                    caller_name = agent.get("name", "")
                    link_callers.add(caller_name)
                else:
                    referenced_missing.add(str(ref))

    plan.ignored_python_tools = sorted(ignored_python)
    plan.missing_tools = sorted(referenced_missing)
    plan.omitted_tools = sorted(referenced_omitted)
    plan.external_mcps = sorted(external_mcp)
    plan.external_networks = sorted(external_networks)
    link_items: ItemsView[str, set[str]] = referenced_links.items()
    sorted_links: List[Tuple[str, set[str]]] = sorted(link_items)
    plan.link_slots = {
        ref: sorted(name for name in callers if name)
        for ref, callers in sorted_links
    }
    plan.links = {ref: configured_links[ref] for ref in plan.link_slots if ref in configured_links}
    demo_leaf_set: set[str] = set(referenced_demo_leaves)
    plan_link_names: set[str] = set(plan.links)
    fallback_names: set[str] = demo_leaf_set - plan_link_names
    plan.demo_link_fallbacks = sorted(fallback_names)
    replaced_names: set[str] = demo_leaf_set & plan_link_names
    plan.replaced_agents = sorted(replaced_names)
    return plan
