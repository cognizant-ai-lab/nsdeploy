import unittest
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestNetworkConfigBuilder(unittest.TestCase):
    """
    Tests the deployed network config built from a deployment plan.
    """

    MCP: str = "https://mcp.example.test/mcp"

    def plan(self) -> DeploymentPlan:
        """
        Build a plan whose front man calls an external MCP server, a link, a dropped tool and a sub-agent.

        :return: The plan.
        """
        front: Dict[str, Any] = {"name": "front", "instructions": "Help.",
                                 "tools": [self.MCP, "partner", "search", "helper"]}
        helper: Dict[str, Any] = {"name": "helper", "instructions": "Assist."}
        config: Dict[str, Any] = {"tools": [front, helper, {"name": "search", "class": "a.B"}]}
        return DeploymentPlan("demo", config, "front", external_mcps=[self.MCP], ignored_python_tools=["search"],
                              link_slots={"partner": ["front"]}, links={"partner": "https://p.example.test/p_net"})

    def test_served_site_proxies_external_mcp_and_keeps_only_agents(self) -> None:
        """
        Check the tool mapping of a served site and that only LLM agents are deployed.
        """
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8080", cruse=False)
        config: Dict[str, Any] = NetworkConfigBuilder.build(self.plan(), options, ServedHostingProfile())
        tools: List[Dict[str, Any]] = config.get("tools")
        self.assertEqual(len(tools), 2)
        self.assertEqual(tools[0].get("tools"),
                         ["http://127.0.0.1:8080/ext-mcp/0/mcp", "https://p.example.test/p_net", "helper"])
        self.assertEqual(config.get("link_labels"), {"https://p.example.test/p_net": "Partner"})
        self.assertEqual(config.get("link_slots"), {})
        self.assertNotIn("cruse", config)
        self.assertNotIn("deployment", config)

    def test_static_bundle_keeps_external_mcp_urls(self) -> None:
        """
        Check that a static bundle calls external MCP servers directly and describes its deployment.
        """
        config: Dict[str, Any] = NetworkConfigBuilder.build(self.plan(), BundleOptions(), StaticHostingProfile())
        self.assertEqual(config.get("tools")[0].get("tools")[0], self.MCP)
        self.assertEqual(config.get("deployment", {}).get("mode"), "static")
        self.assertEqual(config.get("cruse"), {"version": 1})
        self.assertIn("GENERATIVE UI (CRUSE)", config.get("tools")[0].get("instructions"))

    def test_seed_default_model_takes_the_first_named_fallback(self) -> None:
        """
        Check that the first fallback with a model name becomes the default model.
        """
        config: Dict[str, Any] = {"llm_config": {"fallbacks": [{"class": "x"}, {"model_name": "gpt-a"}]}}
        NetworkConfigBuilder.seed_default_model(config)
        self.assertEqual(config.get("llm_config").get("model_name"), "gpt-a")
