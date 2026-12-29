import unittest

from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestServedHostingProfile(unittest.TestCase):
    """
    Tests the hosting profile of a site served by the nsdeploy launcher or service.
    """

    def test_files_are_served_from_the_site_root(self) -> None:
        """
        Check that the page reaches the site files and the runtime from the site root.
        """
        profile: ServedHostingProfile = ServedHostingProfile()
        self.assertEqual(profile.site_path("theme.css"), "/theme.css")
        self.assertIn('import { boot } from "/runtime/index.js";', profile.boot_script())

    def test_external_mcp_servers_go_through_the_site_proxy(self) -> None:
        """
        Check that an external MCP URL is mapped to the site's same-origin proxy.
        """
        url: str = ServedHostingProfile().external_mcp_url("https://mcp.example.test/mcp", 2, "http://127.0.0.1:8080")
        self.assertEqual(url, "http://127.0.0.1:8080/ext-mcp/2/mcp")

    def test_server_provides_the_runtime_facade_and_links_endpoint(self) -> None:
        """
        Check that the site relies on the server for the runtime, the facade, link updates and the steward.
        """
        profile: ServedHostingProfile = ServedHostingProfile()
        self.assertFalse(profile.copies_runtime())
        self.assertTrue(profile.public_mcp_facade())
        self.assertTrue(profile.writes_private_steward())
        self.assertEqual(profile.link_update_fields(), {"links_endpoint": "/_nsdeploy/links"})

    def test_no_deployment_blocks_or_hosting_files(self) -> None:
        """
        Check that a served site has no deployment blocks and no hosting files.
        """
        profile: ServedHostingProfile = ServedHostingProfile()
        self.assertIsNone(profile.network_deployment(DeploymentPlan("demo", {}, "front")))
        self.assertIsNone(profile.manifest_deployment(True))
        self.assertEqual(profile.hosting_files("demo", ""), {})
