import tempfile
import unittest
from pathlib import Path
from typing import Dict
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.site_source_files import SiteSourceFiles
from nsdeploy.bundle.site_source import DEFAULT_SITE_JS


class TestSiteSourceFiles(unittest.TestCase):
    """
    Tests the files that the editable site source gives a bundle.
    """

    def test_without_site_source_only_the_default_script(self) -> None:
        """
        Check that a bundle without a site source gets the default `site.js` and no assets.
        """
        files: List[BundleFile] = SiteSourceFiles.build(None)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].get_path(), "site.js")
        self.assertEqual(files[0].get_content(), DEFAULT_SITE_JS.encode("utf-8"))

    def test_assets_and_site_script_are_copied(self) -> None:
        """
        Check that every asset file and the site's own `site.js` are copied, and the source is not changed.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            source: Path = Path(temp)
            (source / "assets" / "img").mkdir(parents=True)
            (source / "assets" / "img" / "logo.png").write_bytes(b"\x89PNG")
            (source / "assets" / "notes.txt").write_text("hi")
            (source / "site.js").write_text("export function customize() {}\n")
            contents: Dict[str, bytes] = {}
            bundle_file: BundleFile
            # Index the files by path.
            for bundle_file in SiteSourceFiles.build(source):
                contents[bundle_file.get_path()] = bundle_file.get_content()
            self.assertEqual(contents, {"assets/img/logo.png": b"\x89PNG", "assets/notes.txt": b"hi",
                                        "site.js": b"export function customize() {}\n"})
