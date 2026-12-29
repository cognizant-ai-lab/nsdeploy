import unittest
from typing import List

from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.plan.deployment_report import DeploymentReport


class TestDeploymentReport(unittest.TestCase):
    """
    Tests for the build report, whose headers and bullets nsdeploy_service reads from the build log.
    """

    def _plan(self) -> DeploymentPlan:
        """
        Create a plan that fills every section of the report.

        :return: The plan.
        """
        plan: DeploymentPlan = DeploymentPlan(network_name="net", config={}, front_man="front")
        plan.agents = [{"name": "front"}, {"name": "helper"}]
        plan.ignored_python_tools = ["search"]
        plan.demo_mode_agents = ["helper"]
        plan.missing_tools = ["lost_tool"]
        plan.link_slots = {"booked": ["front"], "maps": [], "weather": ["helper"]}
        plan.links = {"booked": "https://booking.test/booked"}
        plan.demo_link_fallbacks = ["weather"]
        plan.omitted_tools = ["call_agent"]
        plan.external_mcps = ["https://mcp.test/mcp"]
        plan.external_networks = ["https://peer.test/peer"]
        plan.missing_includes = ["registries/missing.hocon"]
        return plan

    def test_the_report_names_each_entry_under_its_section(self) -> None:
        """
        Check the summary, the bullets nsdeploy_service parses and the state of each link slot.
        """
        lines: List[str] = DeploymentReport.generate_report(self._plan()).splitlines()
        self.assertEqual(lines[:3], ["Network:   net", "Front-man: front", "Agents:    2"])
        self.assertEqual(lines[4], "⚠️  Ignored Python coded tools — NOT supported (1):")
        self.assertIn("   • search", lines)
        self.assertIn("⚠️  DEMO-MODE agents — NOT GROUNDED (1): these fabricate", lines)
        self.assertIn("   • helper", lines)
        self.assertIn("⚠️  Missing tools — NOT resolvable (1):", lines)
        self.assertIn("   • lost_tool", lines)
        self.assertIn("   • booked: linked → https://booking.test/booked (demo leaf replaced); called by front", lines)
        self.assertIn("   • maps: pending (link at deploy time or on first call)", lines)
        self.assertIn("   • weather: demo fallback active (replaceable at link time); called by helper", lines)
        self.assertIn("ℹ️  Omitted browser-native adapters (1):", lines)
        self.assertIn("🔌 External MCP servers — PROXIED & callable (1): reached", lines)
        self.assertIn("🌐 Public agent networks — callable (1): loaded", lines)
        self.assertIn("ℹ️  Missing includes (non-fatal, 1):", lines)
        self.assertEqual(lines[-1], "   • registries/missing.hocon")

    def test_a_static_bundle_explains_direct_mcp_calls(self) -> None:
        """
        Check that a static bundle report says MCP servers need CORS, and reports ignored tools as a site does.
        """
        text: str = DeploymentReport.generate_report(self._plan(), static_bundle=True)
        self.assertIn("⚠️  Ignored Python coded tools — NOT supported (1):", text)
        self.assertIn("ℹ️  Omitted browser-native adapters (1):", text)
        self.assertIn("🔌 External MCP servers — DIRECT & callable with CORS (1):", text)

    def test_empty_sections_are_left_out(self) -> None:
        """
        Check that a plan without findings reports only the summary.
        """
        plan: DeploymentPlan = DeploymentPlan(network_name="net", config={}, front_man="front")
        self.assertEqual(DeploymentReport.generate_report(plan), "Network:   net\nFront-man: front\nAgents:    0")


if __name__ == "__main__":
    unittest.main()
