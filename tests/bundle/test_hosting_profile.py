import unittest

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class TestHostingProfile(unittest.TestCase):
    """
    Tests the hosting profile interface.
    """

    def test_every_method_needs_an_implementation(self) -> None:
        """
        Check that each method of the interface raises NotImplementedError.
        """
        profile: HostingProfile = HostingProfile()
        plan: DeploymentPlan = DeploymentPlan("demo", {}, "front")
        with self.assertRaises(NotImplementedError):
            profile.site_path("theme.css")
        with self.assertRaises(NotImplementedError):
            profile.external_mcp_url("https://mcp.example.test/mcp", 0, "")
        with self.assertRaises(NotImplementedError):
            profile.link_update_fields()
        with self.assertRaises(NotImplementedError):
            profile.public_mcp_facade()
        with self.assertRaises(NotImplementedError):
            profile.network_deployment(plan)
        with self.assertRaises(NotImplementedError):
            profile.manifest_deployment(False)
        with self.assertRaises(NotImplementedError):
            profile.boot_script()
        with self.assertRaises(NotImplementedError):
            profile.copies_runtime()
        with self.assertRaises(NotImplementedError):
            profile.writes_private_steward()
        with self.assertRaises(NotImplementedError):
            profile.hosting_files("demo", "")
