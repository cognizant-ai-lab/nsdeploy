import unittest
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.linking_metadata import LinkingMetadata
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestLinkingMetadata(unittest.TestCase):
    """
    Tests the public import and export description of a deployed network.
    """

    @staticmethod
    def plan() -> DeploymentPlan:
        """
        Build a plan with one linked and one pending link slot.

        :return: The plan.
        """
        return DeploymentPlan("demo", {}, "front", link_slots={"partner": ["front"], "later": ["front"]},
                              links={"partner": "https://partner.example.test/partner_net"})

    def test_imports_report_linked_and_pending_slots(self) -> None:
        """
        Check that a linked slot names its target and a pending slot does not.
        """
        profile: ServedHostingProfile = ServedHostingProfile()
        result: Dict[str, Any] = LinkingMetadata.build(self.plan(), "https://site.example.test/", profile)
        imports: List[Dict[str, Any]] = result.get("imports")
        self.assertEqual(imports[0].get("status"), "linked")
        self.assertEqual(imports[0].get("target"), "https://partner.example.test/partner_net")
        self.assertEqual(imports[1].get("status"), "pending")
        self.assertNotIn("target", imports[1])
        self.assertEqual(result.get("site"), "https://site.example.test")
        self.assertEqual(result.get("exports")[0].get("url"), "https://site.example.test/demo")

    def test_static_bundle_keeps_link_updates_in_the_browser(self) -> None:
        """
        Check that a static bundle without a site URL has no links endpoint and no site.
        """
        result: Dict[str, Any] = LinkingMetadata.build(self.plan(), "", StaticHostingProfile())
        self.assertEqual(result.get("link_updates"), {"mode": "browser-local"})
        self.assertNotIn("links_endpoint", result)
        self.assertNotIn("site", result)
        self.assertEqual(result.get("exports")[0].get("url"), "demo")

    def test_served_site_uses_the_links_endpoint(self) -> None:
        """
        Check that a served site sends link updates to its links endpoint.
        """
        result: Dict[str, Any] = LinkingMetadata.build(self.plan(), "http://127.0.0.1:8080", ServedHostingProfile())
        self.assertEqual(result.get("links_endpoint"), "/_nsdeploy/links")
