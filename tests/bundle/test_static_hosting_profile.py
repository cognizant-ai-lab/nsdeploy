import unittest
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestStaticHostingProfile(unittest.TestCase):
    """
    Tests the hosting profile of a static bundle.
    """

    def test_files_are_relative_to_the_page(self) -> None:
        """
        Check that the page reaches the site files and the runtime relative to itself.
        """
        profile: StaticHostingProfile = StaticHostingProfile()
        self.assertEqual(profile.site_path("demo.network.json"), "./demo.network.json")
        self.assertIn('import { boot } from "./runtime/index.js";', profile.boot_script())
        self.assertIn("sandboxWorkerUrl", profile.boot_script())

    def test_external_mcp_servers_are_called_directly(self) -> None:
        """
        Check that an external MCP URL is kept as it is.
        """
        url: str = "https://mcp.example.test/mcp"
        self.assertEqual(StaticHostingProfile().external_mcp_url(url, 3, "https://site.example.test"), url)

    def test_bundle_is_self_contained(self) -> None:
        """
        Check that the bundle copies the runtime, has no facade or steward, and keeps link updates in the browser.
        """
        profile: StaticHostingProfile = StaticHostingProfile()
        self.assertTrue(profile.copies_runtime())
        self.assertFalse(profile.public_mcp_facade())
        self.assertFalse(profile.writes_private_steward())
        self.assertEqual(profile.link_update_fields(), {"link_updates": {"mode": "browser-local"}})

    def test_deployment_blocks(self) -> None:
        """
        Check the deployment blocks of the network config and the manifest.
        """
        profile: StaticHostingProfile = StaticHostingProfile()
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        network: Dict[str, Any] = profile.network_deployment(plan)
        self.assertEqual(network.get("mode"), "static")
        self.assertEqual(network.get("link_persistence"), "browser-local")
        manifest: Dict[str, Any] = profile.manifest_deployment(True)
        self.assertTrue(manifest.get("browser_mock"))
        self.assertFalse(manifest.get("public_mcp_facade"))

    def test_hosting_files(self) -> None:
        """
        Check that the bundle gets the hosting files of a static host.
        """
        files: Dict[str, str] = StaticHostingProfile().hosting_files("demo", "")
        paths: List[str] = sorted(files)
        self.assertEqual(paths, [".htaccess", "STATIC_HOSTING.md", "_headers"])
