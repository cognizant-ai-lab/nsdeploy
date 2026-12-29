#!/usr/bin/env python3
"""Verify this service still works against the nsdeploy it has been dropped into.

`nsdeploy_service/` needs no patches to nsdeploy, so upgrading it is "replace
everything, drop this folder back in". What has to survive an upgrade is the contract
between the two, which has three parts. Two of them fail *silently*:

* the service scrapes nsdeploy's human-readable stdout for tool and agent names
  (`summarize_build`). A reworded section header empties those fields with no error
  — a network then shows 0 agents and no warnings while running perfectly;
* it reads keys out of the generated bundle. A renamed key or file does the same.

The third is the names `themespec.py` and `bundler.py` import in process. Those fail
loudly, as an ImportError at start-up, but they are listed here too so that an
upgrade reports every break at once rather than one per restart.

Run after every nsdeploy upgrade, from the nsdeploy root:

    python nsdeploy_service/scripts/check-nsdeploy-integration.py

Exit 0 = safe to build an image. Then run one smoke deploy.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SERVICE: Path = Path(__file__).resolve().parents[1]
ROOT: Path = SERVICE.parent

# --- the service must remain self-contained ---------------------------------
SELF_CONTAINED: list[tuple[str, str]] = [
    ("nsdeploy_service/trust.py", "TLS trust is owned by the service"),
    ("nsdeploy_service/_bootstrap/sitecustomize.py",
     "child processes get trust without patching nsdeploy"),
    ("nsdeploy_service/ui/index.html", "the console ships inside the package"),
    ("nsdeploy_service/pyproject.toml",
     "the service declares its own dependencies, scripts and packaging"),
]

# --- stdout strings summarize_build() scrapes --------------------------------
# Mirrors nsdeploy_service/supervisor.py::_SECTIONS and _EXT_MCP_RE.
REPORT_MARKERS: list[tuple[str, str, str]] = [
    ("nsdeploy/plan/deployment_report.py", "Ignored Python coded tools", "ignored_python_tools names"),
    ("nsdeploy/plan/deployment_report.py", "DEMO-MODE agents", "demo_mode_agents names"),
    ("nsdeploy/plan/deployment_report.py", "Missing tools", "missing_tools names"),
    ("nsdeploy/serve/launcher.py", "External MCP (proxied):", "external_mcps URLs"),
    ("nsdeploy/plan/deployment_report.py", "→", "bullet arrow separator"),
]

# --- names imported in process ----------------------------------------------
# Deployments drive nsdeploy as a CLI. These two modules do not: themespec.py
# restyles a built bundle without a rebuild, and bundler.py builds a static bundle,
# which is a build product with no process to supervise. Each import is at module
# level, so a rename upstream stops the service at start-up rather than mid-request.
IN_PROCESS: list[tuple[str, str, str]] = [
    ("nsdeploy/bundle/bundle_generator.py", "class BundleGenerator", "bundler generates the static bundle"),
    ("nsdeploy/bundle/bundle_generator.py", "def generate", "the method bundler calls"),
    ("nsdeploy/bundle/bundle_options.py", "class BundleOptions", "the build options bundler passes"),
    ("nsdeploy/bundle/theme_css.py", "class ThemeCss", "themespec writes a build's own stylesheet"),
    ("nsdeploy/plan/resolve.py", "def resolve_hocon", "bundler resolves the uploaded HOCON"),
    ("nsdeploy/plan/resolve.py", "def build_plan", "bundler classifies the resolved config"),
    ("nsdeploy/plan/deployment_plan.py", "class DeploymentPlan", "the plan bundler reads front_man from"),
    ("nsdeploy/dependency_sources/dependency_workspace_factory.py", "class DependencyWorkspaceFactory",
     "the factory bundler selects a workspace from"),
    ("nsdeploy/dependency_sources/dependency_workspace_factory.py", "def github",
     "bundler resolves includes from the repo"),
    ("nsdeploy/dependency_sources/dependency_workspace_factory.py", "def local",
     "bundler resolves includes from a checkout"),
    ("nsdeploy/dependency_sources/dependency_workspace_factory.py", "DEFAULT_REPO",
     "the repo DependencyWorkspaceFactory.github defaults to"),
    ("nsdeploy/dependency_sources/dependency_workspace_factory.py", "DEFAULT_REF",
     "the ref DependencyWorkspaceFactory.github defaults to"),
    ("nsdeploy/interfaces/dependency_workspace.py", "class DependencyWorkspace",
     "what resolve_hocon and build_plan take"),
    ("nsdeploy/bundle/theme.py", "def propose_theme", "bundler asks for an opt-in theme"),
    ("nsdeploy/bundle/theme.py", "DEFAULT_THEME_MODEL", "the model propose_theme defaults to"),
    ("nsdeploy/bundle/theme.py", "class ThemeSpec", "the spec both modules build and merge"),
    ("nsdeploy/bundle/theme.py", "DEFAULT_COLORS", "themespec starts from the default look"),
    ("nsdeploy/bundle/theme.py", "DEFAULT_FONT", "themespec starts from the default look"),
    ("nsdeploy/bundle/theme.py", "_COLOR_RE", "themespec accepts the colours a build accepts"),
    ("nsdeploy/bundle/site_source.py", "def load_site_theme", "themespec reads the editable source"),
    ("nsdeploy/bundle/site_source.py", "def site_source_exists",
     "themespec tests for an editable source"),
    ("nsdeploy/bundle/static_hosting_profile.py", "class StaticHostingProfile", "the static-bundle profile"),
]

# --- generated bundle contract ----------------------------------------------
BUNDLE: list[tuple[str, str, str]] = [
    ("nsdeploy/bundle/bundle_generator.py", "agent-manifest.json", "manifest filename"),
    ("nsdeploy/bundle/bundle_generator.py", ".network.json", "network JSON filename"),
    ("nsdeploy/bundle/manifest_builder.py", "agent_mcp", "front_man lives under manifest.agent_mcp"),
    ("nsdeploy/bundle/linking_metadata.py", "nsdeploy-link/v1", "linking protocol version"),
    ("nsdeploy/bundle/agent_mcp_metadata.py", "nsdeploy-agent-mcp/v1", "agent-mcp protocol version"),
    ("nsdeploy/connection/public_network_gateway.py", "class PublicAgentMcpGateway",
     "class path baked into every generated steward HOCON"),
]

# --- optional: only needed for the port-per-deployment model -----------------
OPTIONAL: list[tuple[str, str, str]] = [
    ("nsdeploy/__main__.py", '"--host"',
     "site --host flag — required only when DEPLOY_HOST is not 127.0.0.1 "
     "(port-per-deployment). Hostname routing does not need it."),
]


def read(rel: str) -> str | None:
    try:
        return (ROOT / rel).read_text(encoding="utf-8")
    except OSError:
        return None


def section(title: str, items: list[tuple[str, str, str]], kind: str = "fail") -> int:
    print(f"\n{title}\n{'-' * len(title)}")
    problems: int = 0
    entry: tuple[str, str, str]
    for entry in items:
        rel: str
        needle: str
        label: str
        rel, needle, label = entry[0], entry[1], entry[2]
        text: str | None = read(rel)
        ok: bool = text is not None and needle in text
        if ok:
            mark: str = "OK  "
        elif kind == "warn":
            mark = "NOTE"
        else:
            mark = "FAIL"
            problems += 1
        print(f"  {mark}  {label}")
        if not ok:
            reason: str = "file missing" if text is None else f"{needle!r} not found"
            print(f"        in {rel}: {reason}")
    return problems


def present(title: str, items: list[tuple[str, str]]) -> int:
    print(f"\n{title}\n{'-' * len(title)}")
    problems: int = 0
    rel: str
    label: str
    for rel, label in items:
        ok: bool = (ROOT / rel).exists()
        print(f"  {'OK  ' if ok else 'FAIL'}  {label}")
        if not ok:
            problems += 1
            print(f"        missing: {rel}")
    return problems


def cli_contract() -> int:
    print("\nCLI contract (service -> nsdeploy)\n" + "-" * 33)
    main: str = read("nsdeploy/__main__.py") or ""
    sup: str = read("nsdeploy_service/supervisor.py") or ""
    accepted: set[str] = set(re.findall(r'ap\.add_argument\("(--[a-z-]+)"', main))
    try:
        block: str = sup[sup.index("def _command"):sup.index("def _spawn")]
    except ValueError:
        print("  FAIL  could not locate Supervisor._command")
        return 1
    passed: set[str] = set(re.findall(r'"(--[a-z-]+)"', block))
    # --host is emitted conditionally; it is covered under optional extras.
    required: list[str] = sorted(passed - {"--host"})
    missing: list[str] = [f for f in required if f not in accepted]
    flag: str
    for flag in required:
        print(f"  {'OK  ' if flag in accepted else 'FAIL'}  {flag}")
    if missing:
        print(f"        -> nsdeploy does not accept: {', '.join(missing)}")
        print("        -> every deployment would exit 2 at argparse")
    return len(missing)


def main() -> int:
    print(f"nsdeploy integration check\nnsdeploy root: {ROOT}\nservice:       {SERVICE}")
    problems: int = 0
    problems += present("Service is self-contained", SELF_CONTAINED)
    problems += cli_contract()
    problems += section("stdout markers scraped by summarize_build "
                        "(SILENT data loss if reworded)", REPORT_MARKERS)
    problems += section("Generated bundle contract", BUNDLE)
    problems += section("Imported in process by themespec.py and bundler.py "
                        "(ImportError at start-up if renamed)", IN_PROCESS)
    section("Optional — only for the port-per-deployment model", OPTIONAL, kind="warn")

    print()
    if problems:
        print(f"{problems} problem(s). The service will not work correctly against this "
              f"nsdeploy until they are resolved.")
        return 1
    print("All required checks passed.")
    print("Next: one smoke deploy, and confirm network.agent_count > 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
