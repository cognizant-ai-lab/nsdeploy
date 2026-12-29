import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_generator import BundleGenerator
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.bundle_output import BundleOutput
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestBundleGenerator(unittest.TestCase):
    """
    Tests the generator of a site bundle. The golden-output tests compare whole bundles; these tests check the parts
    that the generator itself decides.
    """

    @staticmethod
    def plan() -> DeploymentPlan:
        """
        Build a small deployment plan.

        :return: A plan with one agent.
        """
        return DeploymentPlan("demo", {"tools": [{"name": "front", "instructions": "Help."}]}, "front")

    @staticmethod
    def paths(output: BundleOutput) -> List[str]:
        """
        List the file paths of an output.

        :param output: The bundle output.
        :return: The paths, in output order.
        """
        paths: List[str] = []
        bundle_file: BundleFile
        # Collect the path of each file.
        for bundle_file in output.get_files():
            paths.append(bundle_file.get_path())
        return paths

    def test_build_writes_nothing_and_names_every_file(self) -> None:
        """
        Check that a static build lists its files and stale stewards without touching the disk.
        """
        output: BundleOutput = BundleGenerator.build(self.plan(), BundleOptions(), StaticHostingProfile(), {})
        paths: List[str] = self.paths(output)
        self.assertIn("demo.network.json", paths)
        self.assertIn("agent-manifest.json", paths)
        self.assertIn("runtime/index.js", paths)
        self.assertIn("_headers", paths)
        self.assertNotIn("demo_private_steward.hocon", paths)
        self.assertEqual(output.get_removed_paths(), ["demo_private_steward.hocon", "private-steward.hocon"])
        self.assertEqual(output.get_manifest().get("networks")[0].get("hocon"), "./demo.network.json")
        self.assertIn("NONE configured", output.get_notes()[0])

    def test_served_build_has_a_steward_and_no_runtime(self) -> None:
        """
        Check that a served build adds the private steward, removes only the legacy steward and copies no runtime.
        """
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8080")
        output: BundleOutput = BundleGenerator.build(self.plan(), options, ServedHostingProfile(), {})
        paths: List[str] = self.paths(output)
        self.assertIn("demo_private_steward.hocon", paths)
        self.assertNotIn("runtime/index.js", paths)
        self.assertNotIn("_headers", paths)
        self.assertEqual(output.get_removed_paths(), ["private-steward.hocon"])

    def test_generate_keeps_links_and_refreshes_the_steward_manifest(self) -> None:
        """
        Check that generation keeps earlier link bindings and writes the steward manifest of a served site.
        """
        plan: DeploymentPlan = DeploymentPlan("demo", {"tools": [{"name": "front", "instructions": "Help."}]},
                                              "front", link_slots={"weather": ["front"]})
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            out_dir: Path = Path(temp) / "demo"
            out_dir.mkdir()
            (out_dir / "links.json").write_text(json.dumps(
                {"version": 1, "networks": {"demo": {"weather": "https://weather.example.test/weather"}}}))
            options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8080")
            BundleGenerator.generate(plan, options, ServedHostingProfile(), out_dir)
            links: Dict[str, Any] = json.loads((out_dir / "links.json").read_text())
            self.assertEqual(links.get("networks").get("demo"), {"weather": "https://weather.example.test/weather"})
            self.assertTrue((out_dir / "demo_private_steward.hocon").is_file())
            self.assertIn('"demo/demo_private_steward.hocon": true', (Path(temp) / "manifest.hocon").read_text())

    def test_malformed_action_page_writes_nothing(self) -> None:
        """
        Check that a refused action page stops the generation before anything is written.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            out_dir: Path = Path(temp) / "demo"
            options: BundleOptions = BundleOptions(action_pages=["form"])
            with self.assertRaises(ValueError):
                BundleGenerator.generate(self.plan(), options, StaticHostingProfile(), out_dir)
            self.assertFalse(out_dir.exists())
