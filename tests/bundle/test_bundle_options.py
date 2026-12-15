import dataclasses
import unittest

from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.theme import ThemeSpec


class TestBundleOptions(unittest.TestCase):
    """
    Tests the read-only build options of a site bundle.
    """

    def test_defaults_build_a_cruse_site_on_byok_and_the_ts_package(self) -> None:
        """
        Check that the defaults turn CRUSE and the TS-package runtime on, and the mock LLM off.
        """
        options: BundleOptions = BundleOptions()
        self.assertTrue(options.cruse)
        self.assertTrue(options.ts_package)
        self.assertFalse(options.mock_llm)
        self.assertEqual(options.site_base, "")
        self.assertEqual(options.theme, ThemeSpec())

    def test_options_are_read_only(self) -> None:
        """
        Check that an option cannot be changed after the options are made.
        """
        options: BundleOptions = BundleOptions(site_base="https://site.example.test")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            setattr(options, "site_base", "https://other.example.test")
