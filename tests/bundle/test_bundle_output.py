import unittest
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_output import BundleOutput


class TestBundleOutput(unittest.TestCase):
    """
    Tests the output of a bundle generation.
    """

    def test_getters_return_the_given_parts(self) -> None:
        """
        Check that each getter returns what the constructor was given.
        """
        files: List[BundleFile] = [BundleFile("index.html", "<!DOCTYPE html>")]
        output: BundleOutput = BundleOutput(files, ["private-steward.hocon"], {"brand": "Demo"}, ["a note"])
        self.assertIs(output.get_files(), files)
        self.assertEqual(output.get_removed_paths(), ["private-steward.hocon"])
        self.assertEqual(output.get_manifest(), {"brand": "Demo"})
        self.assertEqual(output.get_notes(), ["a note"])
