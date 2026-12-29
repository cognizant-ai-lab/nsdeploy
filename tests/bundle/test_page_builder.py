import unittest

from nsdeploy.bundle.page_builder import PageBuilder
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.bundle.theme import ThemeSpec


class TestPageBuilder(unittest.TestCase):
    """
    Tests the page that boots the browser runtime.
    """

    def test_served_page_loads_files_from_the_site_root(self) -> None:
        """
        Check that a served page loads the stylesheet and the runtime from the site root.
        """
        page: str = PageBuilder.build(ThemeSpec(), "Demo", ServedHostingProfile())
        self.assertIn('href="/theme.css"', page)
        self.assertIn('from "/runtime/index.js"', page)
        self.assertIn('<div id="app">Loading Demo...</div>', page)

    def test_static_page_loads_files_relative_to_itself(self) -> None:
        """
        Check that a static page loads the stylesheet and the runtime relative to the page.
        """
        page: str = PageBuilder.build(ThemeSpec(), "Demo", StaticHostingProfile())
        self.assertIn('href="./theme.css"', page)
        self.assertIn('from "./runtime/index.js"', page)

    def test_title_is_escaped_and_theme_body_replaces_the_mount(self) -> None:
        """
        Check that the title is HTML-escaped and a theme body is used as the page body.
        """
        theme: ThemeSpec = ThemeSpec.coerce({"body": '<div id="app" data-ns-layout="fixed"></div>'})
        page: str = PageBuilder.build(theme, "A & B", ServedHostingProfile())
        self.assertIn("<title>A &amp; B</title>", page)
        self.assertIn('<div id="app" data-ns-layout="fixed"></div>', page)
        self.assertNotIn("Loading", page)
