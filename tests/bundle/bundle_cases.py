from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.bundle.bundle_generator import BundleGenerator
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.bundle.theme import ThemeSpec


class BundleCases:
    """
    Builds the site bundles that the golden-output tests compare with their snapshots.

    Each case is a fixed plan and fixed generation options, so the same case always produces the same files. The
    plans are built directly rather than resolved from HOCON, so that the snapshots cover only bundle generation.
    """

    FIXTURES: Path = Path(__file__).resolve().parent / "fixtures"
    STATIC_CASES: List[str] = ["static_basic", "static_full", "static_no_cruse_mock_llm"]
    SERVED_CASES: List[str] = ["served_basic", "served_full"]
    STATIC_SITE_BASE: str = "https://agents.example.test/golden"
    SERVED_SITE_BASE: str = "http://127.0.0.1:8080"
    EXTERNAL_MCP: str = "https://mcp.example.test/mcp"
    EXTERNAL_NETWORK: str = "https://peer.example.test/peer_net"
    PARTNER_URL: str = "https://partner.example.test/partner_net"

    @staticmethod
    def all_cases() -> List[str]:
        """
        List every golden case name.

        :return: The static cases followed by the served cases.
        """
        return BundleCases.STATIC_CASES + BundleCases.SERVED_CASES

    @staticmethod
    def basic_plan() -> DeploymentPlan:
        """
        Build a plan with two LLM agents and no external tools, links or actions.

        :return: The plan.
        """
        agents: List[Dict[str, Any]] = [
            {"name": "front", "function": {"description": "Answers questions about the golden town."},
             "instructions": "Answer questions about the golden town.", "tools": ["helper"]},
            {"name": "helper", "function": {"description": "Looks up town facts."},
             "instructions": "Look up town facts."},
        ]
        config: Dict[str, Any] = {
            "metadata": {"description": "Basic golden network.", "sample_queries": ["What is open today?"]},
            "tools": agents,
        }
        return DeploymentPlan("golden_basic", config, "front", agents=agents)

    @staticmethod
    def full_plan() -> DeploymentPlan:
        """
        Build a plan that uses every kind of tool reference that bundle generation rewrites.

        The front man calls a sub-agent, an external MCP server, a public agent network, a linked peer, an ignored
        Python coded tool, an omitted adapter and a missing tool. The sub-agent calls a pending link slot.

        :return: The plan.
        """
        front: Dict[str, Any] = {
            "name": "front", "function": {"description": "Plans trips in the golden town."},
            "instructions": "Plan trips in the golden town.",
            "tools": ["planner", BundleCases.EXTERNAL_MCP, BundleCases.EXTERNAL_NETWORK, "partner", "search",
                      "call_agent", "missing_tool"],
        }
        planner: Dict[str, Any] = {
            "name": "planner", "function": {"description": "Builds an itinerary."},
            "instructions": "Build an itinerary.", "tools": ["pending_peer"],
        }
        agents: List[Dict[str, Any]] = [front, planner]
        config: Dict[str, Any] = {
            "metadata": {"description": "Full golden network.",
                         "sample_queries": ["Plan a weekend trip.", "Book a room for two."]},
            "llm_config": {"model_name": "gpt-4o-mini"},
            "tools": [front, planner, {"name": "search", "class": "ddgs_search.DdgsSearch"},
                      {"name": "call_agent", "class": "neuro_san.coded_tools.call_agent.CallAgent"}],
        }
        return DeploymentPlan(
            "golden_full", config, "front", agents=agents,
            ignored_python_tools=["search"], omitted_tools=["call_agent"], missing_tools=["missing_tool"],
            external_mcps=[BundleCases.EXTERNAL_MCP], external_networks=[BundleCases.EXTERNAL_NETWORK],
            link_slots={"partner": ["front"], "pending_peer": ["planner"]},
            links={"partner": BundleCases.PARTNER_URL},
        )

    @staticmethod
    def full_theme() -> ThemeSpec:
        """
        Build a theme with a composed layout and a welcome form.

        :return: The sanitized theme.
        """
        data: Dict[str, Any] = {
            "brand": "Golden Travel", "icon": "🧭", "tagline": "Trips planned by agents.",
            "hero": "Tell us where you want to go.", "font": "Georgia, serif", "radius": 12,
            "colors": {"primary": "#7c3aed", "accent": "#db2777"},
            "welcome": {"message": "Where to?",
                        "widget": {"title": "Trip", "schema": {
                            "type": "object", "properties": {"city": {"type": "string", "title": "City"}},
                            "required": ["city"]}, "submitLabel": "Plan"}},
            "style": ".golden-hero{font-weight:700}",
            "body": ('<div class="golden-hero">Golden Travel</div>'
                     '<div id="app" data-ns-layout="composed"><div data-ns-slot="header"></div>'
                     '<main data-ns-slot="chat"></main><aside data-ns-slot="agents"></aside>'
                     '<div data-ns-slot="settings"></div></div>'),
        }
        return ThemeSpec.coerce(data)

    @staticmethod
    def discovered_actions() -> Dict[str, Any]:
        """
        Build a discovered-actions catalog with one enabled and one disabled operation.

        :return: The catalog.
        """
        return {"version": 1, "actions": [
            {"id": "book_room", "enabled": True, "method": "POST", "url": "https://agents.example.test/api/book"},
            {"id": "cancel_room", "enabled": False, "method": "POST",
             "url": "https://agents.example.test/api/cancel"},
        ]}

    @staticmethod
    def build(case: str, root: Path) -> Path:
        """
        Generate the bundle of one case below a directory.

        The bundle is written to `root/<network name>`. A served case also writes the steward manifest to
        `root/manifest.hocon`, so the whole of `root` is the output to compare.

        :param case: The case name, one of `all_cases()`.
        :param root: An empty directory for the output.
        :return: The bundle directory.
        :raises ValueError: If the case name is unknown.
        """
        static_bundle: bool = case in BundleCases.STATIC_CASES
        if not static_bundle and case not in BundleCases.SERVED_CASES:
            raise ValueError(f"Unknown golden case: {case}")
        full: bool = case.endswith("_full")
        plan: DeploymentPlan = BundleCases.full_plan() if full else BundleCases.basic_plan()
        site_base: str = BundleCases.SERVED_SITE_BASE
        mock_router: str = f"{site_base}/v1"
        byok_router: str = f"{site_base}/byok/v1"
        if static_bundle:
            site_base = "" if case == "static_basic" else BundleCases.STATIC_SITE_BASE
            mock_router = "browser://mock"
            byok_router = "https://api.openai.com/v1"
        theme: Optional[ThemeSpec] = BundleCases.full_theme() if full else None
        site_source: Optional[Path] = BundleCases.FIXTURES / "site_source" if full else None
        out_dir: Path = root / plan.network_name
        profile: HostingProfile = StaticHostingProfile() if static_bundle else ServedHostingProfile()
        options: BundleOptions
        if full:
            options = BundleOptions(mock_router=mock_router, byok_router=byok_router, site_base=site_base, theme=theme,
                                    site_source_dir=site_source,
                                    private_steward_sites={"golden_basic": "https://basic.example.test"},
                                    action_pages=["/booking"], action_modules=["/js/cart.js"],
                                    action_caller_origins=["https://caller.example.test"],
                                    discovered_actions=BundleCases.discovered_actions())
        else:
            no_cruse: bool = case == "static_no_cruse_mock_llm"
            options = BundleOptions(mock_router=mock_router, byok_router=byok_router, site_base=site_base,
                                    cruse=not no_cruse, mock_llm=no_cruse, ts_package=not no_cruse)
        BundleGenerator.generate(plan, options, profile, out_dir)
        return out_dir
