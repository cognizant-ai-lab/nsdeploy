import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from typing import Dict

from filelock import FileLock

from nsdeploy.connection.steward_config import StewardConfig
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestStewardConfig(unittest.TestCase):
    """
    Tests for the private steward HOCON and the private steward manifest.
    """

    def setUp(self) -> None:
        self.temp: tempfile.TemporaryDirectory[str] = (
            tempfile.TemporaryDirectory())  # pylint: disable=consider-using-with; closed in tearDown
        self.root: Path = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_private_steward_is_generated_for_any_public_site(self) -> None:
        """
        Check that the private steward runs public sites through the gateway and lists the known sites.
        """
        plan: DeploymentPlan = DeploymentPlan(
            network_name="harbor_services", config={"metadata": {"description": "Harbor services"}},
            front_man="harbor_front",
            links={"harbor_guide": "http://127.0.0.1:8091/harbor_guide"},
        )
        hocon: str = StewardConfig.build_private_steward_hocon(
            plan,
            "https://harbor.example",
            {"town_hall": "https://town-hall.example"},
        )
        self.assertIn('"class": "nsdeploy.connection.public_network_gateway.PublicAgentNetworkGateway"', hocon)
        self.assertIn('"mode": "fetch-and-run"', hocon)
        self.assertIn('"max_execution_seconds": 3600', hocon)
        self.assertIn('"mode": "open"', hocon)
        self.assertIn("https://harbor.example/mcp", hocon)
        self.assertIn("https://harbor.example/harbor_services", hocon)
        self.assertIn("http://127.0.0.1:8091/harbor_guide", hocon)
        self.assertIn("https://town-hall.example", hocon)
        self.assertIn("Never invent example domains or hostnames", hocon)
        self.assertIn("After the operator confirms an action", hocon)

    def test_a_link_replaces_a_known_site_of_the_same_name(self) -> None:
        """
        Check that the plan's link wins over a known site of the same name, and blank known sites are dropped.
        """
        plan: DeploymentPlan = DeploymentPlan(network_name="harbor", config={}, front_man="front",
                                              links={"guide": "http://link.example/guide/"})
        known: Dict[str, str] = {"guide": "http://known.example/guide", "blank": "  ", "": "http://nameless"}
        hocon: str = StewardConfig.build_private_steward_hocon(plan, "", known)
        config: Dict[str, Any] = json.loads(hocon)
        metadata: Dict[str, Any] = config.get("metadata")
        self.assertEqual(metadata.get("public_sites"), {"guide": "http://link.example/guide"})

    def test_a_site_without_a_base_uses_a_relative_manifest(self) -> None:
        """
        Check that without a site base the manifest is relative and there is no MCP fallback.
        """
        plan: DeploymentPlan = DeploymentPlan(network_name="harbor", config={}, front_man="front")
        hocon: str = StewardConfig.build_private_steward_hocon(plan, "")
        config: Dict[str, Any] = json.loads(hocon)
        metadata: Dict[str, Any] = config.get("metadata")
        execution: Dict[str, Any] = metadata.get("public_execution")
        self.assertEqual(execution.get("manifest"), "agent-manifest.json")
        self.assertIsNone(execution.get("mcp_fallback"))
        self.assertEqual(metadata.get("public_sites"), {})

    def test_private_steward_manifest_collects_multiple_bundles(self) -> None:
        """
        Check that the manifest lists the steward of each bundle, sorted and relative, and only the active ones.
        """
        root: Path = self.root / "cailville"
        (root / "harbor_guide").mkdir(parents=True)
        (root / "deneman_place").mkdir(parents=True)
        (root / "harbor_guide" / "harbor_guide_private_steward.hocon").write_text("{}")
        (root / "deneman_place" / "deneman_place_private_steward.hocon").write_text("{}")
        manifest: Path = StewardConfig.write_private_steward_manifest(root)
        contents: str = manifest.read_text()
        self.assertIn('"harbor_guide/harbor_guide_private_steward.hocon": true', contents)
        self.assertIn('"deneman_place/deneman_place_private_steward.hocon": true', contents)
        self.assertNotIn(str(root.resolve()), contents)
        self.assertLess(contents.index("deneman_place_private_steward"),
                        contents.index("harbor_guide_private_steward"))

        manifest = StewardConfig.write_private_steward_manifest(root, active_networks=["deneman_place"])
        contents = manifest.read_text()
        self.assertIn("deneman_place_private_steward", contents)
        self.assertNotIn("harbor_guide_private_steward", contents)

    def test_the_manifest_write_waits_for_the_lock(self) -> None:
        """
        Check that the manifest is not written while another writer holds the manifest lock.
        """
        root: Path = self.root.resolve() / "cailville"
        (root / "harbor_guide").mkdir(parents=True)
        (root / "harbor_guide" / "harbor_guide_private_steward.hocon").write_text("{}")
        manifest: Path = root / StewardConfig.MANIFEST_NAME
        held: FileLock = FileLock(root / StewardConfig.MANIFEST_LOCK_NAME)
        writer: threading.Thread = threading.Thread(target=StewardConfig.write_private_steward_manifest, args=(root,))
        with held:
            writer.start()
            writer.join(timeout=0.5)
            self.assertTrue(writer.is_alive())
            self.assertFalse(manifest.exists())
        writer.join(timeout=10)
        self.assertFalse(writer.is_alive())
        self.assertIn('"harbor_guide/harbor_guide_private_steward.hocon": true', manifest.read_text())


if __name__ == "__main__":
    unittest.main()
