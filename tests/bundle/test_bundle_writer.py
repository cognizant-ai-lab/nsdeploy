import tempfile
import unittest
from pathlib import Path
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_output import BundleOutput
from nsdeploy.bundle.bundle_writer import BundleWriter


class TestBundleWriter(unittest.TestCase):
    """
    Tests the writer of a site bundle directory.
    """

    def test_write_removes_stale_files_and_keeps_others(self) -> None:
        """
        Check that the writer creates directories, deletes the named stale files and keeps unnamed files.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            out_dir: Path = Path(temp) / "site"
            out_dir.mkdir()
            (out_dir / "private-steward.hocon").write_text("stale")
            (out_dir / "added-by-host.txt").write_text("keep")
            metadata: BundleFile = BundleFile(".well-known/nsdeploy.json", "{}")
            site_js: BundleFile = BundleFile("site.js", "export {};\n")
            files: List[BundleFile] = [metadata, site_js]
            BundleWriter(out_dir).write(BundleOutput(files, ["private-steward.hocon", "missing.hocon"], {}, []))
            self.assertEqual((out_dir / ".well-known" / "nsdeploy.json").read_text(), "{}")
            self.assertEqual((out_dir / "site.js").read_text(), "export {};\n")
            self.assertFalse((out_dir / "private-steward.hocon").exists())
            self.assertEqual((out_dir / "added-by-host.txt").read_text(), "keep")

    def test_read_json_tolerates_a_missing_or_broken_file(self) -> None:
        """
        Check that reading a missing or malformed JSON file gives an empty dictionary.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            writer: BundleWriter = BundleWriter(Path(temp))
            self.assertEqual(writer.read_json("links.json"), {})
            (Path(temp) / "links.json").write_text("{not json")
            self.assertEqual(writer.read_json("links.json"), {})
            (Path(temp) / "links.json").write_text('{"version": 1}')
            self.assertEqual(writer.read_json("links.json"), {"version": 1})
