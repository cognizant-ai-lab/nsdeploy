import unittest

from nsdeploy.bundle.theme_css import ThemeCss
from nsdeploy.theme import ThemeSpec


class TestThemeCss(unittest.TestCase):
    """
    Tests the theme stylesheet and its layout guards.
    """

    def test_default_theme_gets_the_full_viewport_shell(self) -> None:
        """
        Check that a theme without a body gets the fixed full-viewport shell.
        """
        css: str = ThemeCss.build(ThemeSpec())
        self.assertTrue(css.startswith(":root{--ns-font:"))
        self.assertIn("#app{height:100vh;overflow:hidden}", css)
        self.assertNotIn(ThemeCss.COMPOSED_GUARD, css)

    def test_composed_theme_gets_the_guards(self) -> None:
        """
        Check that a theme body without a fixed layout gets the composed-layout guards after its style.
        """
        body: str = ('<div id="app" data-ns-layout="composed"><div data-ns-slot="header"></div>'
                     '<main data-ns-slot="chat"></main><aside data-ns-slot="agents"></aside></div>')
        theme: ThemeSpec = ThemeSpec.coerce({"body": body, "style": ".note{color:green}"})
        self.assertTrue(theme.body)
        css: str = ThemeCss.build(theme)
        self.assertTrue(css.endswith(f".note{{color:green}}\n{ThemeCss.COMPOSED_GUARD}\n"))

    def test_root_vars_use_the_theme_colors(self) -> None:
        """
        Check that the root rule holds the theme's primary color and radius.
        """
        theme: ThemeSpec = ThemeSpec.coerce({"colors": {"primary": "#7c3aed"}, "radius": 12})
        root: str = ThemeCss.root_vars(theme)
        self.assertIn("--ns-primary:#7c3aed;", root)
        self.assertIn("--ns-radius:12px;", root)
