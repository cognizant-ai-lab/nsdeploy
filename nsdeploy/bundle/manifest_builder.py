from typing import Any
from typing import Dict
from typing import List
from urllib.parse import ParseResult
from urllib.parse import urlparse

from nsdeploy.bundle.agent_mcp_metadata import AgentMcpMetadata
from nsdeploy.bundle.branding import Branding
from nsdeploy.bundle.linking_metadata import LinkingMetadata
from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.theme import ThemeSpec


class ManifestBuilder:
    """
    Builds `agent-manifest.json`, the document that the browser runtime and peer sites read.
    """

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def build(plan: DeploymentPlan, mock_router: str, byok_router: str, site_base: str, theme: ThemeSpec,
              static_bundle: bool = False, mock_llm: bool = False) -> Dict[str, Any]:
        """
        Build the manifest of a deployed network.

        :param plan: The deployment plan.
        :param mock_router: The URL of the mock LLM router.
        :param byok_router: The URL of the BYOK LLM proxy.
        :param site_base: The public base URL of the site.
        :param theme: The site theme.
        :param static_bundle: Whether the output is a static bundle without Python services.
        :param mock_llm: Whether the site defaults to the mock LLM router.
        :return: The manifest document.
        """
        meta: Dict[str, Any] = plan.metadata()
        front_fn: Dict[str, Any] = plan.front_man_function()
        description: str = (front_fn.get("description") or meta.get("description") or plan.network_name).strip()
        description = theme.tagline or description
        llm_router: Dict[str, Any] = {
            "base_url": mock_router if mock_llm else byok_router,
            "mock": mock_llm,
            "byok_router": byok_router,
        }
        if mock_llm:
            llm_router["mock_router"] = mock_router
        manifest: Dict[str, Any] = {
            "brand": Branding.display(plan, theme),
            "networks": [
                {
                    "name": plan.network_name,
                    "front_man": plan.front_man,
                    "hocon": (f"./{plan.network_name}.network.json" if static_bundle
                              else f"/{plan.network_name}.network.json"),
                    "description": description,
                    "tags": ["deployed", "nsdeploy"],
                    "sample_queries": meta.get("sample_queries", []) or [],
                }
            ],
            # Real BYOK is the safe production default. The deterministic mock is available only when the
            # developer enables it for this build.
            "llm_router": llm_router,
            "allowed_peers": ManifestBuilder.allowed_peers(plan, site_base),
            "peer_policy": {
                "mode": "open",
                "deny_origins": [],
                "note": ("Public agent sites are reachable like web pages; "
                         "credentials and capabilities do not transfer."),
            },
            "agent_mcp": AgentMcpMetadata.build(plan, site_base, available=not static_bundle),
            "theme": {"primary": theme.colors.get("primary")},
            "linking": LinkingMetadata.build(plan, site_base, static_bundle=static_bundle),
        }
        if static_bundle:
            manifest["deployment"] = {
                "mode": "static",
                "self_contained_runtime": True,
                "browser_mock": mock_llm,
                "direct_byok": True,
                "direct_mcp_requires_cors": True,
                "public_mcp_facade": False,
            }
        if theme.welcome:  # LLM-proposed branded landing form (greeting + intake widget)
            welcome: Dict[str, Any] = dict(theme.welcome)
            welcome.setdefault("message", theme.hero or "")
            manifest["welcome"] = welcome
        return manifest

    @staticmethod
    def allowed_peers(plan: DeploymentPlan, site_base: str) -> List[str]:
        """
        List the peer origins for runtimes that still use an allow-list.

        Current runtimes use `peer_policy.mode=open`; the list keeps older runtimes working.

        :param plan: The deployment plan.
        :param site_base: The public base URL of the site.
        :return: The unique origins, in order: the site itself when it proxies external MCP servers, then the
            origins of the linked networks and of the public agent networks.
        """
        candidates: List[str] = []
        if site_base and plan.external_mcps:
            candidates.append(site_base)
        url: str
        # Add the origin of each linked network.
        for url in plan.links.values():
            candidates.append(ManifestBuilder.origin(url))
        # Add the origin of each public agent network that a tool calls directly.
        for url in plan.external_networks:
            candidates.append(ManifestBuilder.origin(url))
        peers: List[str] = []
        candidate: str
        # Keep each non-empty origin once, in first-seen order.
        for candidate in candidates:
            if candidate and candidate not in peers:
                peers.append(candidate)
        return peers

    @staticmethod
    def origin(url: str) -> str:
        """
        Return the origin of a URL.

        Unlike `PublicUrl.origin`, this accepts local and private hosts, which local deployments link to.

        :param url: The URL.
        :return: The scheme and network location, or an empty string when the URL has neither.
        """
        parsed: ParseResult = urlparse(url)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""
