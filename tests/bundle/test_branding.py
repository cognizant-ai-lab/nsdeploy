import unittest

from nsdeploy.bundle.branding import Branding
from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.bundle.theme import ThemeSpec


class TestBranding(unittest.TestCase):
    """
    Tests the display names that Branding derives from a network name and a theme.
    """

    def test_brandize_turns_separators_into_title_case_words(self) -> None:
        """
        Check that underscores and hyphens become spaces between title-case words.
        """
        self.assertEqual(Branding.brandize("golden_travel-desk"), "Golden Travel Desk")

    def test_display_uses_the_network_name_without_a_theme_brand(self) -> None:
        """
        Check that a theme without a brand or icon shows the brandized network name.
        """
        plan: DeploymentPlan = DeploymentPlan("golden_travel", {}, "front")
        self.assertEqual(Branding.display(plan, ThemeSpec()), "Golden Travel")

    def test_display_puts_the_icon_before_the_theme_brand(self) -> None:
        """
        Check that the theme icon precedes the theme brand.
        """
        plan: DeploymentPlan = DeploymentPlan("golden_travel", {}, "front")
        theme: ThemeSpec = ThemeSpec.coerce({"brand": "Trips", "icon": "🧭"})
        self.assertEqual(Branding.display(plan, theme), "🧭 Trips")
