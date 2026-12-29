"""Decentralized agent-network linker.

The linker has no catalog or shared state. It compares imports in local HOCONs with
exports from other local HOCONs or explicitly supplied peer-site manifests, then
writes an outbound-link sidecar owned by the calling network.
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from dataclasses import field
from http.client import HTTPResponse
from pathlib import Path
from typing import Any
from typing import Dict
from typing import Iterable
from typing import ItemsView
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from urllib.parse import ParseResult
from urllib.parse import urljoin
from urllib.parse import urlparse

from nsdeploy.dependency_sources.dependency_workspace_factory import DEFAULT_REF
from nsdeploy.dependency_sources.dependency_workspace_factory import DEFAULT_REPO
from nsdeploy.dependency_sources.dependency_workspace_factory import DependencyWorkspaceFactory
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace
from nsdeploy.plan.resolve import BROWSER_OMITTED_TOOLS
from nsdeploy.plan.resolve import DEMO_MODE_MARKER
from nsdeploy.plan.resolve import expand_embedded_network_refs
from nsdeploy.plan.resolve import resolve_hocon


@dataclass
class NetworkDescription:  # pylint: disable=too-many-instance-attributes; plain record
    """
    Description of one agent network: its front man, aliases, dangling imports and where it is served.
    """

    network: str
    front_man: str
    aliases: List[str]
    imports: Dict[str, List[str]] = field(default_factory=dict)
    url: str = ""
    path: Optional[Path] = None
    site: str = ""
    links_endpoint: str = ""


def _is_url(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def _configured_links(config: Dict[str, Any]) -> Dict[str, str]:
    result: Dict[str, str] = {}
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
        if isinstance(ref, str) and _is_url(url):
            result[ref] = url.rstrip("/")
    return result


# pylint: disable-next=too-many-locals
def describe_config(config: Dict[str, Any], network: str, path: Optional[Path] = None) -> NetworkDescription:
    """
    Describe a network from its parsed HOCON configuration.

    :param config: The parsed network configuration.
    :param network: The network name.
    :param path: The HOCON file the configuration came from, if local.
    :return: The network description.
    """
    tools: List[Any] = config.get("tools", []) or []
    names: Set[Any] = {item.get("name") for item in tools if isinstance(item, dict) and item.get("name")}
    agents: List[Dict[str, Any]] = [
        item for item in tools
        if isinstance(item, dict) and "instructions" in item and "class" not in item and "toolbox" not in item
    ]
    front_man: str = agents[0].get("name", "") if agents else ""
    linked: Dict[str, str] = _configured_links(config)
    demo_leaves: Set[Any] = {
        item.get("name") for item in agents
        if item.get("name")
        and DEMO_MODE_MARKER in (item.get("instructions") or "")
        and not (item.get("tools") or [])
    }
    imports: Dict[str, set[str]] = {}
    agent: Dict[str, Any]
    ref: Any
    ref_callers: Set[str] = set()
    caller_name: str = ""
    for agent in agents:
        for ref in agent.get("tools", []) or []:
            if not isinstance(ref, str) or _is_url(ref) or ref in BROWSER_OMITTED_TOOLS:
                continue
            if ref in names and ref not in demo_leaves:
                continue
            if ref not in linked:
                ref_callers = imports.setdefault(ref, set())
                caller_name = agent.get("name", "")
                ref_callers.add(caller_name)

    meta: Dict[str, Any] = config.get("metadata", {}) or {}
    configured_aliases: Any = meta.get("link_aliases", []) or config.get("link_exports", []) or []
    if isinstance(configured_aliases, str):
        configured_aliases = [configured_aliases]
    aliases: List[str] = [network, front_man]
    item: Any
    for item in configured_aliases:
        alias: Any = item
        entry: Dict[str, Any] = {}
        if not isinstance(item, str):
            entry = item or {}
            alias = entry.get("alias") or entry.get("name")
        if alias:
            aliases.append(alias)
    unique_aliases: Dict[str, None] = dict.fromkeys(a for a in aliases if a)
    alias_list: List[str] = list(unique_aliases)
    import_items: ItemsView[str, Set[str]] = imports.items()
    sorted_imports: List[Tuple[str, Set[str]]] = sorted(import_items)
    import_map: Dict[str, List[str]] = {ref: sorted(c for c in callers if c) for ref, callers in sorted_imports}
    return NetworkDescription(
        network=network,
        front_man=front_man,
        aliases=alias_list,
        imports=import_map,
        path=path,
    )


def _fetch_json(url: str) -> Dict[str, Any]:
    request: urllib.request.Request = urllib.request.Request(url, headers={"Accept": "application/json",
                                                                           "User-Agent": "nsdeploy-linker/0.1"})
    response: HTTPResponse
    raw: bytes = b""
    text: str = ""
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read()
        text = raw.decode("utf-8")
        return json.loads(text)


# pylint: disable-next=too-many-locals,too-many-statements
def describe_peer(site_url: str) -> List[NetworkDescription]:
    """Read a peer's decentralized manifest, with legacy manifest fallback."""
    parsed: ParseResult = urlparse(site_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"invalid peer URL: {site_url}")
    base: str = f"{parsed.scheme}://{parsed.netloc}/"
    well_known_url: str = ""
    manifest_url: str = ""
    try:
        well_known_url = urljoin(base, ".well-known/nsdeploy.json")
        linking: Dict[str, Any] = _fetch_json(well_known_url)
    except (OSError, ValueError, urllib.error.HTTPError):
        manifest_url = urljoin(base, "agent-manifest.json")
        manifest: Dict[str, Any] = _fetch_json(manifest_url)
        linking = manifest.get("linking") or {}
        if not linking:
            descriptions: List[NetworkDescription] = []
            entry: Dict[str, Any]
            entry_url: str = ""
            entry_desc: NetworkDescription
            for entry in manifest.get("networks", []) or []:
                name: str = entry.get("name", "")
                if name:
                    entry_url = urljoin(base, name)
                    entry_desc = NetworkDescription(name, name, [name], url=entry_url)
                    descriptions.append(entry_desc)
            return descriptions

    pending_by_network: Dict[str, Dict[str, List[str]]] = {}
    item: Dict[str, Any]
    for item in linking.get("imports", []) or []:
        if item.get("status", "pending") != "pending":
            continue
        source_network: str = item.get("network", "")
        reference: str = item.get("reference", "")
        network_pending: Dict[str, List[str]] = {}
        if source_network and reference:
            network_pending = pending_by_network.setdefault(source_network, {})
            network_pending[reference] = item.get("callers", []) or []

    descriptions = []
    export: Dict[str, Any]
    for export in linking.get("exports", []) or []:
        network: str = export.get("network", "")
        if not network:
            continue
        target: Any = export.get("url") or urljoin(base, network)
        if not _is_url(target):
            target = urljoin(base, str(target))
        front_man: str = export.get("front_man", "")
        alias_values: List[str] = export.get("aliases", []) or [network]
        unique_aliases: Dict[str, None] = dict.fromkeys(alias_values)
        alias_list: List[str] = list(unique_aliases)
        target_url: str = target.rstrip("/")
        imports: Dict[str, List[str]] = pending_by_network.get(network, {})
        site_value: str = linking.get("site") or base
        site: str = site_value.rstrip("/")
        updates_value: Any = linking.get("link_updates")
        link_updates: Dict[str, Any] = updates_value or {}
        update_mode: Any = link_updates.get("mode")
        links_endpoint: str = ("" if update_mode == "browser-local"
                               else linking.get("links_endpoint", "/_nsdeploy/links"))
        export_desc: NetworkDescription = NetworkDescription(
            network=network,
            front_man=front_man,
            aliases=alias_list,
            url=target_url,
            imports=imports,
            site=site,
            links_endpoint=links_endpoint,
        )
        descriptions.append(export_desc)
    return descriptions


def update_peer_link(source: NetworkDescription, reference: str, target: str) -> None:
    """
    Ask a peer site to link one of its dangling references to a target URL.

    :param source: The peer network whose reference is linked.
    :param reference: The dangling reference name.
    :param target: The URL the reference links to.
    :raises OSError: If the peer is static or the update fails.
    """
    if not source.links_endpoint:
        raise OSError(
            f"peer site {source.site or source.network} is static; its links are "
            "browser-local and cannot be updated remotely"
        )
    site_base: str = source.site.rstrip("/")
    endpoint_path: str = source.links_endpoint.lstrip("/")
    endpoint: str = urljoin(site_base + "/", endpoint_path)
    payload_json: str = json.dumps({
        "network": source.network,
        "reference": reference,
        "target": target,
    })
    body: bytes = payload_json.encode("utf-8")
    request: urllib.request.Request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "nsdeploy-linker/0.1"},
    )
    response: HTTPResponse
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status < 200 or response.status >= 300:
            raise OSError(f"peer link update returned HTTP {response.status}")


def sidecar_path(hocon_path: Path) -> Path:
    """
    Return the link sidecar file path for a HOCON file.

    :param hocon_path: The network HOCON path.
    :return: The sidecar path, with a ".links.json" suffix.
    """
    return hocon_path.with_suffix(".links.json")


def load_link_file(path: Path, network: str) -> Dict[str, str]:
    """
    Load a network's links from a link file.

    :param path: The link file path.
    :param network: The network whose links are read.
    :return: The links by reference name, or an empty dict when the file is missing.
    :raises ValueError: If the file cannot be read or parsed.
    """
    if not path.is_file():
        return {}
    text: str = ""
    try:
        text = path.read_text(encoding="utf-8")
        doc: Any = json.loads(text)
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid link file {path}: {exc}") from exc
    values: Dict[str, Any] = {}
    networks: Dict[str, Any] = {}
    if "networks" in doc:
        networks = doc.get("networks") or {}
        values = networks.get(network) or {}
    else:
        values = doc.get("links") or doc
    return {
        ref: url.rstrip("/") for ref, url in values.items()
        if isinstance(ref, str) and _is_url(url)
    }


def write_link_file(path: Path, network: str, links: Dict[str, str]) -> None:
    """
    Write a network's links to a link file.

    :param path: The link file path.
    :param network: The network whose links are written.
    :param links: The links by reference name.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    link_items: ItemsView[str, str] = links.items()
    sorted_links: List[Tuple[str, str]] = sorted(link_items)
    ordered_links: Dict[str, str] = dict(sorted_links)
    doc: Dict[str, Any] = {"version": 1, "networks": {network: ordered_links}}
    doc_json: str = json.dumps(doc, indent=2)
    path.write_text(doc_json + "\n", encoding="utf-8")


def load_deploy_links(hocon_path: Path, network: str, explicit_path: Optional[Path] = None,
                      inline: Optional[Iterable[str]] = None) -> Dict[str, str]:
    """
    Load a network's deploy-time links from its link file plus inline NAME=URL bindings.

    :param hocon_path: The network HOCON path, used to find the sidecar link file.
    :param network: The network name.
    :param explicit_path: An explicit link file path overriding the sidecar.
    :param inline: Inline NAME=URL bindings that override file links.
    :return: The links by reference name.
    :raises ValueError: If the link file or an inline binding is invalid.
    """
    path: Path = explicit_path or sidecar_path(hocon_path)
    has_file: bool = path.is_file()
    links: Dict[str, str] = load_link_file(path, network) if has_file else {}
    binding: str
    for binding in inline or []:
        ref: str
        url: str
        ref, url = parse_assignment(binding, "link")
        links[ref] = url.rstrip("/")
    return links


def parse_assignment(value: str, label: str) -> tuple[str, str]:
    """
    Parse a NAME=URL command-line assignment.

    :param value: The assignment text.
    :param label: The option name used in error messages.
    :return: The name and URL.
    :raises ValueError: If the assignment is not NAME=http(s)://...
    """
    if "=" not in value:
        raise ValueError(f"--{label} must be NAME=URL, got: {value}")
    name: str
    url: str
    name, url = value.split("=", 1)
    name = name.strip()
    url = url.strip()
    if not name or not _is_url(url):
        raise ValueError(f"--{label} must be NAME=http(s)://..., got: {value}")
    return name, url


def _norm(value: str) -> str:
    lowered: str = value.lower()
    normalized: str = re.sub(r"[^a-z0-9]", "", lowered)
    return normalized


def _matches(reference: str, export: NetworkDescription) -> bool:
    wanted: str = _norm(reference)
    return any(_norm(alias) == wanted for alias in export.aliases)


# pylint: disable-next=too-many-locals,too-many-branches,too-many-statements  # single CLI flow
def run_link_command(argv: Optional[List[str]] = None) -> int:
    """
    Run the "nsdeploy link" command.

    :param argv: The command-line arguments; defaults to sys.argv.
    :return: The process exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        prog="nsdeploy link",
        description="Link dangling agent references to explicitly supplied HOCONs or peer sites.",
    )
    parser.add_argument("hocons", nargs="+", help="local network HOCONs to inspect")
    parser.add_argument("--peer", action="append", default=[], help="existing nsDeploy site URL (repeatable)")
    parser.add_argument("--site", action="append", default=[], metavar="NETWORK=URL",
                        help="deployment URL for a local HOCON network (repeatable)")
    parser.add_argument("--bind", action="append", default=[], metavar="[NETWORK.]REF=URL",
                        help="explicit outbound binding; NETWORK prefix is required with multiple HOCONs")
    parser.add_argument("--studio", default=None, help="local neuro-san-studio checkout")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub studio repo (default {DEFAULT_REPO})")
    parser.add_argument("--ref", default=DEFAULT_REF, help=f"Git ref (default {DEFAULT_REF})")
    parser.add_argument("--dry-run", action="store_true", help="show matches without writing sidecars")
    args: argparse.Namespace = parser.parse_args(argv)

    paths: List[Path] = [Path(value).resolve() for value in args.hocons]
    missing: List[str] = [str(path) for path in paths if not path.is_file()]
    missing_text: str = ""
    if missing:
        missing_text = ", ".join(missing)
        parser.error("HOCON not found: " + missing_text)
    workspace: DependencyWorkspace
    if args.studio:
        workspace = DependencyWorkspaceFactory.local(args.studio)
    else:
        workspace = DependencyWorkspaceFactory.github(args.repo, args.ref)

    local: List[NetworkDescription] = []
    path: Path
    for path in paths:
        config: Dict[str, Any]
        missing_includes: List[str]
        config, missing_includes = resolve_hocon(path, workspace)
        expand_embedded_network_refs(config, workspace, missing_includes)
        local_desc: NetworkDescription = describe_config(config, path.stem, path)
        local.append(local_desc)

    site_map: Dict[str, str] = {}
    value: str
    name: str
    url: str
    try:
        for value in args.site:
            name, url = parse_assignment(value, "site")
            site_map[name] = url.rstrip("/")
    except ValueError as exc:
        parser.error(str(exc))
    desc: NetworkDescription
    for desc in local:
        if desc.network in site_map:
            desc.site = site_map[desc.network]
            desc.url = f"{desc.site}/{desc.network}"

    exports: List[NetworkDescription] = list(local)
    peer_descriptions: List[NetworkDescription] = []
    peer: str
    for peer in args.peer:
        try:
            found: List[NetworkDescription] = describe_peer(peer)
            peer_descriptions.extend(found)
            exports.extend(found)
        # Any peer failure is reported and stops the command.
        except Exception as exc:  # pylint: disable=broad-exception-caught
            print(f"error: cannot inspect peer {peer}: {exc}")
            return 2

    explicit: Dict[str, Dict[str, str]] = {desc.network: {} for desc in local}
    key: str
    network: str
    ref: str
    dot: str
    try:
        for value in args.bind:
            key, url = parse_assignment(value, "bind")
            if len(local) == 1:
                network, ref = local[0].network, key
            else:
                network, dot, ref = key.partition(".")
                if not dot or network not in explicit:
                    raise ValueError("with multiple HOCONs, --bind must be NETWORK.REF=URL")
            explicit[network][ref] = url.rstrip("/")
    except ValueError as exc:
        parser.error(str(exc))

    changed: int = 0
    for desc in local:
        output: Path = sidecar_path(desc.path)
        output_exists: bool = output.is_file()
        links: Dict[str, str] = load_link_file(output, desc.network) if output_exists else {}
        links.update(explicit[desc.network])
        print(f"\n{desc.network}: {len(desc.imports)} pending reference(s)")
        callers: List[str]
        for ref, callers in desc.imports.items():
            if ref in links:
                print(f"  linked  {ref} -> {links[ref]}")
                continue
            candidates: List[NetworkDescription]
            candidates = [item for item in exports if item.network != desc.network and item.url and _matches(ref, item)]
            if len(candidates) == 1:
                links[ref] = candidates[0].url
                changed += 1
                print(f"  linked  {ref} -> {candidates[0].url}")
            elif len(candidates) > 1:
                print(f"  pending {ref} (ambiguous: {', '.join(c.url for c in candidates)})")
            else:
                owners: str = f"; called by {', '.join(callers)}" if callers else ""
                print(f"  pending {ref}{owners}")
        should_write: bool = bool(desc.imports or links or explicit[desc.network])
        if not should_write:
            print("  no outbound sidecar needed")
        elif args.dry_run:
            print(f"  would write {output}")
        else:
            write_link_file(output, desc.network, links)
            print(f"  wrote {output}")

    # Reconcile the opposite deployment order: an existing caller can advertise a
    # pending import while the newly supplied local HOCON provides the export.
    for desc in peer_descriptions:
        if not desc.imports:
            continue
        print(f"\n{desc.network} at {desc.site}: {len(desc.imports)} remote pending reference(s)")
        for ref in desc.imports:
            candidates = [
                item for item in exports
                if item is not desc and item.url and item.site != desc.site and _matches(ref, item)
            ]
            if len(candidates) == 1:
                if args.dry_run:
                    print(f"  would link {ref} -> {candidates[0].url}")
                else:
                    try:
                        update_peer_link(desc, ref, candidates[0].url)
                    # Any peer update failure is reported and the remaining references continue.
                    except Exception as exc:  # pylint: disable=broad-exception-caught
                        print(f"  error   {ref}: cannot update {desc.site}: {exc}")
                        continue
                    print(f"  linked  {ref} -> {candidates[0].url}")
                changed += 1
            elif len(candidates) > 1:
                print(f"  pending {ref} (ambiguous: {', '.join(c.url for c in candidates)})")
            else:
                print(f"  pending {ref}")

    print(f"\nLinking complete: {changed} new binding(s); no registry used.")
    return 0
