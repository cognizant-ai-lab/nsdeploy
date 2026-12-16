import unittest
from typing import Any
from typing import Dict

from nsdeploy.bundle.manifest_builder import ManifestBuilder
from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.theme import ThemeSpec


class TestManifestBuilder(unittest.TestCase):
    """
    Tests the agent manifest of a deployed network.
    """

    SITE: str = "http://127.0.0.1:8080"

    def test_served_manifest_defaults_to_byok(self) -> None:
        """
        Check that a served manifest uses the BYOK router and the root network path.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, f"{self.SITE}/v1", f"{self.SITE}/byok/v1",
                                                         self.SITE, ThemeSpec())
        self.assertEqual(manifest.get("llm_router"),
                         {"base_url": f"{self.SITE}/byok/v1", "mock": False, "byok_router": f"{self.SITE}/byok/v1"})
        self.assertEqual(manifest.get("networks")[0].get("hocon"), "/demo.network.json")
        self.assertNotIn("deployment", manifest)

    def test_static_manifest_with_mock_llm(self) -> None:
        """
        Check that a static manifest uses a relative network path, the mock router and a deployment block.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, "browser://mock", "https://api.example.test/v1", "",
                                                         ThemeSpec(), static_bundle=True, mock_llm=True)
        self.assertEqual(manifest.get("llm_router").get("base_url"), "browser://mock")
        self.assertEqual(manifest.get("llm_router").get("mock_router"), "browser://mock")
        self.assertEqual(manifest.get("networks")[0].get("hocon"), "./demo.network.json")
        self.assertTrue(manifest.get("deployment").get("browser_mock"))
        self.assertFalse(manifest.get("agent_mcp").get("available"))

    def test_allowed_peers_are_unique_origins(self) -> None:
        """
        Check that the allowed peers hold the site and each linked or external origin once, in order.
        """
        plan: DeploymentPlan = DeploymentPlan(
            "demo", {}, "front", external_mcps=["https://mcp.example.test/mcp"],
            external_networks=["https://peer.example.test/a", "https://peer.example.test/b", "not a url"],
            links={"partner": "http://127.0.0.1:8093/partner"})
        self.assertEqual(ManifestBuilder.allowed_peers(plan, self.SITE),
                         [self.SITE, "http://127.0.0.1:8093", "https://peer.example.test"])
