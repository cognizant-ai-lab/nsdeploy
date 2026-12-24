import unittest

from nsdeploy.bundle.bundle_file import BundleFile


class TestBundleFile(unittest.TestCase):
    """
    Tests one file of a site bundle.
    """

    def test_text_is_encoded_as_utf8(self) -> None:
        """
        Check that text content is kept as UTF-8 bytes.
        """
        bundle_file: BundleFile = BundleFile("theme.css", "a::before{content:\"✓\"}")
        self.assertEqual(bundle_file.get_path(), "theme.css")
        self.assertEqual(bundle_file.get_content(), "a::before{content:\"✓\"}".encode("utf-8"))

    def test_bytes_are_kept(self) -> None:
        """
        Check that byte content is kept unchanged.
        """
        bundle_file: BundleFile = BundleFile("assets/logo.png", b"\x89PNG\r\n")
        self.assertEqual(bundle_file.get_content(), b"\x89PNG\r\n")
