"""
Generate a runnable, serverless site for the neuro-san-web runtime from a
DeploymentPlan: write the network JSON, an agent-manifest.json and a themed index.html
that the classes of the nsdeploy.bundle package build.

The normal output directory contains site data consumed by nsDeploy's launcher.
Static-bundle mode also copies the browser runtime and emits hosting-header files,
so the directory can be published without Python.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import TextIO
from urllib.parse import urlsplit

from nsdeploy.bundle.agent_mcp_metadata import AgentMcpMetadata
from nsdeploy.bundle.branding import Branding
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.manifest_builder import ManifestBuilder
from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.bundle.page_builder import PageBuilder
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.bundle.theme_css import ThemeCss
from nsdeploy.commerce.steward import add_to_private_network
from nsdeploy.form_actions import action_discovery_config
from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.site_source import DEFAULT_SITE_JS
from nsdeploy.theme import ThemeSpec

# fcntl exists only on POSIX. It locks the shared steward manifest across concurrent deployments in
# write_private_steward_manifest(); without it, as on Windows, the manifest is written unlocked.
try:
    import fcntl  # POSIX-only module
except ImportError:  # pragma: no cover - Windows has no fcntl.
    fcntl = None


DEFAULT_PRIVATE_STEWARD_MAX_EXECUTION_SECONDS: int = 3600
DEFAULT_RUNTIME_DIR: Path = Path(__file__).resolve().parent / "runtime"


def build_private_steward_hocon(
    plan: DeploymentPlan,
    site_base: str,
    known_public_sites: Optional[Dict[str, str]] = None,
) -> str:
    """Create the standard Neuro-SAN network used by the site's operator.

    The gateway accepts a public site URL at run time.  This deliberately avoids
    turning the steward into a generated allow-list: public sites are web
    destinations, while the operator's environment owns the deny policy.
    """
    description: str = plan.metadata().get("description") or plan.network_name
    public_sites: Dict[str, str] = {
        name: str(url).rstrip("/")
        for name, url in sorted((known_public_sites or {}).items())
        if name and str(url).strip()
    }
    if site_base:
        public_sites[plan.network_name] = f"{site_base.rstrip('/')}/{plan.network_name}"
    public_sites.update({name: url.rstrip("/") for name, url in sorted(plan.links.items())})
    public_site_lines: str = "\n".join(f"- {name}: {url}" for name, url in public_sites.items())
    gateway_parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "site_url": {
                "type": "string",
                "description": (
                    "Public nsDeploy site URL or its /mcp endpoint. Known public sites:\n"
                    + public_site_lines
                    + "\nUse an exact URL from this directory; never invent a hostname."
                ),
                "examples": list(public_sites.values()),
            },
            "request": {"type": "string", "description": "The request to make on behalf of the site operator."},
        },
        "required": ["site_url", "request"],
    }
    metadata: Dict[str, Any] = {
        "description": f"Private steward for {plan.network_name}. {description}",
        "steward_kind": "private",
        "public_network": plan.network_name,
        "public_site": site_base.rstrip("/"),
        "public_execution": {
            "mode": "fetch-and-run",
            "manifest": f"{site_base.rstrip('/')}/agent-manifest.json" if site_base else "agent-manifest.json",
            "mcp_fallback": f"{site_base.rstrip('/')}/mcp" if site_base else None,
        },
        "public_sites": public_sites,
        "private_web_policy": {
            "mode": "open",
            "denied_origins": [],
            "denied_networks": [],
            "note": "Open web reachability. Set NSDEPLOY_STEWARD_DENY_ORIGINS for local policy.",
        },
    }
    result: str = """{
  "llm_config": {"model_name": "gpt-4o"},
  "max_execution_seconds": %d,
  "metadata": %s,
  "tools": [
    {
      "name": "private_steward",
      "function": {
        "description": "Represent the site operator in the public agent web. \
Delegate public-site work through the MCP gateway."
      },
      "instructions": %s,
      "tools": ["public_agent_mcp_gateway"]
    },
    {
      "name": "public_agent_mcp_gateway",
      "function": {
        "description": "Fetch and run any trusted public nsDeploy agent network locally. \
The site URL is checked against the local deny policy; MCP is a legacy fallback.",
        "parameters": %s
      },
      "class": "nsdeploy.steward.PublicAgentNetworkGateway"
    }
  ]
}
""" % (
        DEFAULT_PRIVATE_STEWARD_MAX_EXECUTION_SECONDS,
        json.dumps(metadata, indent=2),
        json.dumps(
            "You are the private steward for the operator of the public network. "
            "You may fetch and run any public agent network by URL through public_agent_mcp_gateway. "
            "For known sites, use the exact URL in this directory:\n"
            + public_site_lines
            + "\nNever invent example domains or hostnames. If the needed site is not in the directory, "
            "ask the operator for its public URL before calling it. "
            "After the operator confirms an action, call the relevant known public sites rather than "
            "returning a generic plan. "
            "Do not claim an action was completed unless the remote site returned a result. "
            "Ask for confirmation before irreversible actions.",
        ),
        json.dumps(gateway_parameters, indent=8),
    )
    if (plan.config.get("private_commerce") or {}).get("steward") == "butterpink_family":
        result = json.dumps(add_to_private_network(json.loads(result)), indent=2) + "\n"
    return result


def write_private_steward_manifest(
    manifest_dir: Path,
    active_networks: Optional[List[str]] = None,
) -> Path:
    """Write a Neuro-SAN manifest for every generated steward below ``manifest_dir``.

    Cailville launches several deployments concurrently, so the update is locked
    across processes. Manifest entries are relative to the manifest directory,
    which keeps the generated studio registry portable and readable.
    """
    manifest_dir = manifest_dir.resolve()
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path: Path = manifest_dir / "manifest.hocon"
    active: Optional[Set[str]] = set(active_networks) if active_networks is not None else None
    handle: TextIO
    with manifest_path.open("a+", encoding="utf-8") as handle:
        if fcntl:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            steward_files: List[Path] = sorted(
                path.resolve()
                for bundle_dir in manifest_dir.iterdir()
                if bundle_dir.is_dir() and (active is None or bundle_dir.name in active)
                for path in bundle_dir.glob("*_private_steward.hocon")
                if path.is_file()
            )
            lines: List[str] = ["{"]
            lines.extend(
                f"  {json.dumps(path.relative_to(manifest_dir).as_posix())}: true,"
                for path in steward_files
            )
            lines.append("}")
            content: str = "\n".join(lines) + "\n"
            handle.seek(0)
            handle.truncate()
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            if fcntl:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return manifest_path


# Single build entry point that writes every output file in one pass.
# pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
# pylint: disable=too-many-statements
def generate_site(plan: DeploymentPlan, out_dir: Path, mock_router: str, byok_router: str,
                  site_base: str, cruse: bool = True,
                  theme: Optional[ThemeSpec] = None,
                  site_source_dir: Optional[Path] = None,
                  private_steward_sites: Optional[Dict[str, str]] = None,
                  static_bundle: bool = False,
                  runtime_dir: Optional[Path] = None,
                  actions_file: Optional[Path] = None,
                  action_pages: Optional[List[str]] = None, action_modules: Optional[List[str]] = None,
                  action_caller_origins: Optional[List[str]] = None, action_host_page: bool = False,
                  discovered_actions: Optional[Dict[str, Any]] = None,
                  mock_llm: bool = False, ts_package: bool = True) -> Dict[str, Any]:
    """Build the disposable static output from network data and editable site source."""
    theme = theme or ThemeSpec()
    options: BundleOptions = BundleOptions(
        mock_router=mock_router, byok_router=byok_router, site_base=site_base, cruse=cruse, theme=theme,
        site_source_dir=site_source_dir, private_steward_sites=private_steward_sites, runtime_dir=runtime_dir,
        actions_file=actions_file, action_pages=action_pages, action_modules=action_modules,
        action_caller_origins=action_caller_origins, action_host_page=action_host_page,
        discovered_actions=discovered_actions, mock_llm=mock_llm, ts_package=ts_package)
    # The only test of static_bundle: every difference between the two kinds of site is a profile call.
    profile: HostingProfile = StaticHostingProfile() if static_bundle else ServedHostingProfile()
    out_dir.mkdir(parents=True, exist_ok=True)
    if site_source_dir:
        assets: Path = site_source_dir / "assets"
        if assets.is_dir():
            shutil.copytree(assets, out_dir / "assets", dirs_exist_ok=True)
    network_config: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, profile)
    manifest: Dict[str, Any] = ManifestBuilder.build(plan, options, profile)
    # Site-owned JavaScript is loaded only on its own origin. Peer callers learn
    # schemas through the bridge, never by importing foreign executable code.
    action_source: Optional[Path] = actions_file or (site_source_dir / "actions.js" if site_source_dir else None)
    discovery: Dict[str, Any] = action_discovery_config(action_pages, action_modules, action_caller_origins,
                                                        action_host_page, bool(discovered_actions))
    if discovery:
        manifest["actions"] = {"version": 1, "bridge": "./action-bridge.html", **discovery}
    if discovered_actions:
        manifest["actions"]["catalog"] = "./discovered-actions.json"
        (out_dir / "discovered-actions.json").write_text(json.dumps(discovered_actions, indent=2),
                                                         encoding="utf-8")
    if action_source and action_source.is_file():
        manifest.setdefault("actions", {"version": 1, "bridge": "./action-bridge.html"})["module"] = "./actions.js"
        if action_source.resolve() != (out_dir / "actions.js").resolve():
            shutil.copyfile(action_source, out_dir / "actions.js")
    if "actions" in manifest:
        enabled_count: int = 0
        action: Dict[str, Any]
        # Count the discovered operations that are explicitly enabled.
        for action in (discovered_actions or {}).get("actions", []):
            if action.get("enabled") is True:
                enabled_count += 1
        print("   browser actions: " + ("adapter; " if action_source and action_source.is_file() else "")
              + (f"{enabled_count} discovered operation(s); " if discovered_actions else "")
              + f"{len(action_pages or [])} form page(s), {len(action_modules or [])} existing module(s); "
              + "capabilities checked on the owning origin at runtime")
        if action_host_page:
            print("   host-page forms: local only; embed the widget beside existing native forms. "
                  "Remote callers need --action-page routes or a registered module.")
        if (action_pages or discovered_actions) and not action_caller_origins:
            print("   form actions: remote access disabled; use --action-caller-origin to allow a caller.")
        (out_dir / "action-bridge.html").write_text(
            '<!doctype html><html><head><meta charset="utf-8"><title>Review site action</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head>'
            '<body><p>Site action connection. You may sign in on this site in another tab, then return here.</p>'
            '<script type="module" src="./runtime/action-bridge.js"></script></body></html>', encoding="utf-8")
    else:
        print("   browser actions: NONE configured. Chat/forms collect information only. "
              "Use --action-site for public external forms/APIs, --action-page for existing routes, "
              "--action-host-page for an embedded widget, "
              "or --actions/--action-module for JavaScript. --site-url does not identify an action source.")

    (out_dir / f"{plan.network_name}.network.json").write_text(
        json.dumps(network_config, indent=2), encoding="utf-8")
    (out_dir / "agent-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    agent_mcp: Dict[str, Any] = AgentMcpMetadata.build(plan, site_base, profile)
    (out_dir / "agent-mcp.json").write_text(json.dumps(agent_mcp, indent=2), encoding="utf-8")
    well_known: Path = out_dir / ".well-known"
    well_known.mkdir(parents=True, exist_ok=True)
    (well_known / "nsdeploy.json").write_text(
        json.dumps(manifest["linking"], indent=2), encoding="utf-8")
    (well_known / "nsdeploy-agent.json").write_text(json.dumps(agent_mcp, indent=2), encoding="utf-8")
    steward_path: Path = out_dir / f"{plan.network_name}_private_steward.hocon"
    legacy_steward_path: Path = out_dir / "private-steward.hocon"
    if not profile.writes_private_steward():
        # A private steward is an operator-side Neuro-SAN configuration, not a
        # browser asset. Keep static webroots limited to files the browser or
        # static host actually consumes, and clean up outputs regenerated from
        # older nsDeploy releases.
        obsolete_steward: Path
        for obsolete_steward in (steward_path, legacy_steward_path):
            if obsolete_steward.is_file():
                obsolete_steward.unlink()
        # Do not create an empty operator manifest as a side effect of a fresh
        # static build. If one already exists, refresh it to drop stale entries.
        if (out_dir.parent / "manifest.hocon").is_file():
            write_private_steward_manifest(out_dir.parent)
    else:
        if legacy_steward_path.is_file() and not steward_path.is_file():
            legacy_steward_path.replace(steward_path)
        elif legacy_steward_path.is_file():
            legacy_steward_path.unlink()
        steward_path.write_text(
            build_private_steward_hocon(plan, site_base, private_steward_sites), encoding="utf-8")
        write_private_steward_manifest(out_dir.parent)

    # Preserve valid runtime-created bindings across regeneration. Each site owns
    # only its own outbound map; this file is not a registry or discovery service.
    links_path: Path = out_dir / "links.json"
    existing: Dict[str, Any] = {}
    if links_path.is_file():
        try:
            existing = json.loads(links_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
    old: Dict[str, Any] = ((existing.get("networks") or {}).get(plan.network_name) or {})
    bindings: Dict[str, str] = {ref: url for ref, url in old.items() if ref in plan.link_slots and isinstance(url, str)}
    bindings.update(plan.links)
    links_doc: Dict[str, Any] = {"version": 1, "networks": {plan.network_name: bindings}}
    links_path.write_text(json.dumps(links_doc, indent=2), encoding="utf-8")
    index_html: str = PageBuilder.build(theme, Branding.display(plan, theme), profile)
    if action_pages:
        generated_path: str = urlsplit(site_base).path.rstrip("/")
        page: str
        for page in action_pages:
            path: str = urlsplit(page).path.rstrip("/")
            if path in (generated_path, generated_path + "/index.html") and not re.search(r"<form\b", index_html, re.I):
                print(f"   WARNING: --action-page {page} targets the generated agent page, which has no native forms. "
                      "Point discovery at an existing application route on this origin.")
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    (out_dir / "theme.css").write_text(ThemeCss.build(theme), encoding="utf-8")
    site_js: str = DEFAULT_SITE_JS
    if site_source_dir and (site_source_dir / "site.js").is_file():
        site_js = (site_source_dir / "site.js").read_text(encoding="utf-8")
    (out_dir / "site.js").write_text(site_js, encoding="utf-8")
    (out_dir / "theme.json").write_text(json.dumps(theme.to_dict(), indent=2), encoding="utf-8")
    if profile.copies_runtime():
        source_runtime: Path = (runtime_dir or DEFAULT_RUNTIME_DIR).resolve()
        shutil.copytree(source_runtime, out_dir / "runtime", dirs_exist_ok=True)
        if ts_package:
            # A static host has no launcher to redirect /runtime/index.js, so the
            # bundle's copy of it loads the runtime on the neuro-san TS package instead.
            (out_dir / "runtime" / "index.js").write_text(
                'export * from "./ts-package/index.js";\n', encoding="utf-8")
    hosting_path: str
    hosting_text: str
    # Write each file that configures the web host.
    for hosting_path, hosting_text in profile.hosting_files(plan.network_name, site_base).items():
        (out_dir / hosting_path).write_text(hosting_text, encoding="utf-8")
    return manifest
# pylint: enable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
# pylint: enable=too-many-statements
