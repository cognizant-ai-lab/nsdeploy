import json
import re
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
import unittest

from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.cruse_directive import CruseDirective
from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class CruseDeploymentTests(unittest.TestCase):
    """Tests for CRUSE protocol injection into deployed networks."""

    def test_protocol_injected_at_every_agent_without_mutating_source(self) -> None:
        """Check protocol injected at every agent without mutating source."""
        config: Dict[str, Any] = {"tools": [
            {"name": "root", "instructions": "Root", "tools": ["child"]},
            {"name": "child", "instructions": "Child"},
        ]}
        plan: DeploymentPlan = DeploymentPlan("test", config, "root")
        options: BundleOptions = BundleOptions(site_base="http://localhost:8080")
        result: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(result["cruse"], {"version": 1})
        agent: Dict[str, Any]
        for agent in result["tools"]:
            self.assertIn("At EVERY level of the hierarchy", agent["instructions"])
            self.assertIn("supplement", agent["instructions"])
        self.assertEqual(config["tools"][0]["instructions"], "Root")
        disabled_options: BundleOptions = BundleOptions(site_base="http://localhost:8080", cruse=False)
        disabled: Dict[str, Any] = NetworkConfigBuilder.build(plan, disabled_options, ServedHostingProfile())
        self.assertNotIn("cruse", disabled)
        self.assertEqual(disabled["tools"][1]["instructions"], "Child")

    def test_every_prompt_example_is_valid_json_and_covers_rich_outputs(self) -> None:
        """Check every prompt example is valid json and covers rich outputs."""
        directive: str = CruseDirective.build()
        examples: List[Dict[str, Any]] = [json.loads(line) for line in directive.splitlines()
                                          if line.startswith("{")]
        kinds: Set[Optional[str]] = {example.get("kind") for example in examples}
        self.assertTrue({"form", "choice", "confirm", "info", "report", "table", "chart", "html"} <= kinds)
        block: Optional[re.Match[str]] = re.search(r"```cruse-ui\n(.*?)\n```", directive, re.S)
        self.assertEqual(json.loads(block[1])["version"], 1)


if __name__ == "__main__":
    unittest.main()
