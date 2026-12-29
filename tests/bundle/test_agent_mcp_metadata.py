import unittest
from typing import Any
from typing import Dict

from nsdeploy.bundle.agent_mcp_metadata import AgentMcpMetadata
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestAgentMcpMetadata(unittest.TestCase):
    """
    Tests the description of a site's public MCP facade.
    """

    def test_available_facade_has_an_endpoint_below_the_site(self) -> None:
        """
        Check that a served site publishes its /mcp endpoint and requires caller BYOK credentials.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        result: Dict[str, Any] = AgentMcpMetadata.build(plan, "http://127.0.0.1:8080/", ServedHostingProfile())
        self.assertEqual(result.get("endpoint"), "http://127.0.0.1:8080/mcp")
        self.assertEqual(result.get("front_man"), "front")
        self.assertEqual(result.get("llm_credentials", {}).get("mode"), "caller-byok")

    def test_unavailable_facade_has_no_endpoint(self) -> None:
        """
        Check that a static bundle reports that it has no facade.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        result: Dict[str, Any] = AgentMcpMetadata.build(plan, "", StaticHostingProfile())
        self.assertFalse(result.get("available"))
        self.assertNotIn("endpoint", result)
