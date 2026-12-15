import unittest
from typing import Dict

from nsdeploy.bundle.static_hosting_files import StaticHostingFiles


class TestStaticHostingFiles(unittest.TestCase):
    """
    Tests the optional hosting files of a static bundle.
    """

    def test_builds_the_three_hosting_files(self) -> None:
        """
        Check that the build returns `_headers`, `.htaccess` and `STATIC_HOSTING.md`.
        """
        files: Dict[str, str] = StaticHostingFiles.build("demo")
        self.assertEqual(sorted(files), [".htaccess", "STATIC_HOSTING.md", "_headers"])

    def test_headers_use_the_path_of_the_site_url(self) -> None:
        """
        Check that `_headers` prefixes each public file with the path of the site URL.
        """
        files: Dict[str, str] = StaticHostingFiles.build("demo", "https://host.example.test/agents/")
        headers: str = files.get("_headers")
        self.assertIn("/agents/demo.network.json\n  Access-Control-Allow-Origin: *\n", headers)
        self.assertIn(f"/agents/runtime/sandbox-worker.js\n  Content-Security-Policy: {StaticHostingFiles.WORKER_CSP}",
                      headers)
        self.assertIn("Publish this directory at `/agents`", files.get("STATIC_HOSTING.md"))

    def test_htaccess_matches_the_escaped_file_names(self) -> None:
        """
        Check that `.htaccess` matches the public files by escaped name, without their directories.
        """
        htaccess: str = StaticHostingFiles.htaccess(StaticHostingFiles.public_files("demo"))
        self.assertIn(r'"^(agent\-manifest\.json|demo\.network\.json|links\.json|agent\-mcp\.json|'
                      r'nsdeploy\.json|nsdeploy\-agent\.json)$"', htaccess)
        self.assertNotIn(".well-known", htaccess)
