from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from urllib.parse import ParseResult
from urllib.parse import urlparse

from nsdeploy.bundle.agent_mcp_metadata import AgentMcpMetadata
from nsdeploy.bundle.branding import Branding
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.linking_metadata import LinkingMetadata
from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.bundle.theme import ThemeSpec


class ManifestBuilder:
    """
    Builds `agent-manifest.json`, the document that the browser runtime and peer sites read.
    """

    @staticmethod
    # pylint: disable-next=too-many-locals  # one typed local per manifest value
    def build(plan: DeploymentPlan, options: BundleOptions, profile: HostingProfile) -> Dict[str, Any]:
        """
        Build the manifest of a deployed network.

        :param plan: The deployment plan.
        :param options: The build options: the LLM routers, the site URL, the theme and the mock LLM default.
        :param profile: The hosting profile.
        :return: The manifest document.
        """
        theme: ThemeSpec = options.get_theme()
        mock_llm: bool = options.get_mock_llm()
        meta: Dict[str, Any] = plan.metadata()
        front_fn: Dict[str, Any] = plan.front_man_function()
        raw_description: str = front_fn.get("description") or meta.get("description") or plan.network_name
        description: str = raw_description.strip()
        description = theme.tagline or description
        llm_router: Dict[str, Any] = {
            "base_url": options.get_mock_router() if mock_llm else options.get_byok_router(),
            "mock": mock_llm,
            "byok_router": options.get_byok_router(),
        }
        if mock_llm:
            llm_router["mock_router"] = options.get_mock_router()
        brand: str = Branding.display(plan, theme)
        hocon_path: str = profile.site_path(f"{plan.network_name}.network.json")
        site_base: str = options.get_site_base()
        allowed_peers: List[str] = ManifestBuilder.allowed_peers(plan, site_base)
        agent_mcp: Dict[str, Any] = AgentMcpMetadata.build(plan, site_base, profile)
        linking: Dict[str, Any] = LinkingMetadata.build(plan, site_base, profile)
        manifest: Dict[str, Any] = {
            "brand": brand,
            "networks": [
                {
                    "name": plan.network_name,
                    "front_man": plan.front_man,
                    "hocon": hocon_path,
                    "description": description,
                    "tags": ["deployed", "nsdeploy"],
                    "sample_queries": meta.get("sample_queries", []) or [],
                }
            ],
            # Real BYOK is the safe production default. The deterministic mock is available only when the
            # developer enables it for this build.
            "llm_router": llm_router,
            "allowed_peers": allowed_peers,
            "peer_policy": {
                "mode": "open",
                "deny_origins": [],
                "note": ("Public agent sites are reachable like web pages; "
                         "credentials and capabilities do not transfer."),
            },
            "agent_mcp": agent_mcp,
            "theme": {"primary": theme.colors.get("primary")},
            "linking": linking,
        }
        deployment: Optional[Dict[str, Any]] = profile.manifest_deployment(mock_llm)
        if deployment is not None:
            manifest["deployment"] = deployment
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
        peer_origin: str
        # Add the origin of each linked network.
        for url in plan.links.values():
            peer_origin = ManifestBuilder.origin(url)
            candidates.append(peer_origin)
        # Add the origin of each public agent network that a tool calls directly.
        for url in plan.external_networks:
            peer_origin = ManifestBuilder.origin(url)
            candidates.append(peer_origin)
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
