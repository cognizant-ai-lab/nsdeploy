from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.bundle.theme import ThemeSpec


class Branding:
    """
    Derives the display names of a deployed network from its name and theme.
    """

    @staticmethod
    def brandize(network_name: str) -> str:
        """
        Turn a network or reference name into a title-case display name.

        :param network_name: The name, with `_` or `-` between words.
        :return: The display name, for example "Golden Travel" for "golden_travel".
        """
        underscores_spaced: str = network_name.replace("_", " ")
        spaced: str = underscores_spaced.replace("-", " ")
        display_name: str = spaced.title()
        return display_name

    @staticmethod
    def display(plan: DeploymentPlan, theme: ThemeSpec) -> str:
        """
        Build the brand shown in the page title and the manifest.

        :param plan: The deployment plan.
        :param theme: The site theme.
        :return: The theme icon and brand, or the brandized network name when the theme has no brand.
        """
        brand: str = theme.brand or Branding.brandize(plan.network_name)
        if theme.icon:
            return f"{theme.icon} {brand}".strip()
        return brand
