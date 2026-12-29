import json
import unittest
from typing import Any
from typing import Dict

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.links_file import LinksFile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestLinksFile(unittest.TestCase):
    """
    Tests `links.json`, the outbound link bindings of a site.
    """

    def test_keeps_earlier_bindings_of_current_slots_and_plan_links_win(self) -> None:
        """
        Check that earlier bindings of the plan's slots stay, others go, and the plan's links replace them.
        """
        slots: Dict[str, Any] = {"weather": ["front"], "maps": ["front"]}
        links: Dict[str, str] = {"maps": "https://maps.example.test/maps"}
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front", link_slots=slots, links=links)
        previous: Dict[str, Any] = {"networks": {"demo": {"weather": "https://old.example.test/weather",
                                                          "maps": "https://old.example.test/maps",
                                                          "gone": "https://old.example.test/gone",
                                                          "bad": 3}}}
        bundle_file: BundleFile = LinksFile.build(plan, previous)
        document: Dict[str, Any] = json.loads(bundle_file.get_content())
        self.assertEqual(bundle_file.get_path(), "links.json")
        self.assertEqual(document, {"version": 1, "networks": {"demo": {
            "weather": "https://old.example.test/weather", "maps": "https://maps.example.test/maps"}}})

    def test_no_earlier_file(self) -> None:
        """
        Check that without an earlier file only the plan's links are written.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        document: Dict[str, Any] = json.loads(LinksFile.build(plan, {}).get_content())
        self.assertEqual(document, {"version": 1, "networks": {"demo": {}}})
