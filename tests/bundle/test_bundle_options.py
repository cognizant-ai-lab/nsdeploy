import unittest
from pathlib import Path

from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.theme import ThemeSpec


class TestBundleOptions(unittest.TestCase):
    """
    Tests the read-only build options of a site bundle.
    """

    def test_defaults_build_a_cruse_site_on_byok_and_the_ts_package(self) -> None:
        """
        Check that the defaults turn CRUSE and the TS-package runtime on, and the mock LLM off.
        """
        options: BundleOptions = BundleOptions()
        self.assertTrue(options.get_cruse())
        self.assertTrue(options.get_ts_package())
        self.assertFalse(options.get_mock_llm())
        self.assertFalse(options.get_action_host_page())
        self.assertEqual(options.get_site_base(), "")
        self.assertEqual(options.get_theme(), ThemeSpec())
        self.assertIsNone(options.get_site_source_dir())
        self.assertIsNone(options.get_discovered_actions())

    def test_getters_return_the_given_options(self) -> None:
        """
        Check that each getter returns the option given to the constructor.
        """
        theme: ThemeSpec = ThemeSpec(brand="Demo")
        options: BundleOptions = BundleOptions(
            mock_router="browser://mock", byok_router="https://api.example.test/v1",
            site_base="https://site.example.test", cruse=False, theme=theme, site_source_dir=Path("site"),
            private_steward_sites={"peer": "https://peer.example.test"}, runtime_dir=Path("runtime"),
            actions_file=Path("actions.js"), action_pages=["/book"], action_modules=["./booking.js"],
            action_caller_origins=["https://caller.example.test"], action_host_page=True,
            discovered_actions={"version": 1}, mock_llm=True, ts_package=False)
        self.assertEqual(options.get_mock_router(), "browser://mock")
        self.assertEqual(options.get_byok_router(), "https://api.example.test/v1")
        self.assertEqual(options.get_site_base(), "https://site.example.test")
        self.assertFalse(options.get_cruse())
        self.assertIs(options.get_theme(), theme)
        self.assertEqual(options.get_site_source_dir(), Path("site"))
        self.assertEqual(options.get_private_steward_sites(), {"peer": "https://peer.example.test"})
        self.assertEqual(options.get_runtime_dir(), Path("runtime"))
        self.assertEqual(options.get_actions_file(), Path("actions.js"))
        self.assertEqual(options.get_action_pages(), ["/book"])
        self.assertEqual(options.get_action_modules(), ["./booking.js"])
        self.assertEqual(options.get_action_caller_origins(), ["https://caller.example.test"])
        self.assertTrue(options.get_action_host_page())
        self.assertEqual(options.get_discovered_actions(), {"version": 1})
        self.assertTrue(options.get_mock_llm())
        self.assertFalse(options.get_ts_package())
