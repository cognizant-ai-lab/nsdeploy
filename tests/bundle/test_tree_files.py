import tempfile
import unittest
from pathlib import Path
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.tree_files import TreeFiles


class TestTreeFiles(unittest.TestCase):
    """
    Tests the bundle files built from a directory tree.
    """

    @staticmethod
    def paths(files: List[BundleFile]) -> List[str]:
        """
        List the bundle paths of files.

        :param files: The bundle files.
        :return: The paths, in order.
        """
        paths: List[str] = []
        bundle_file: BundleFile
        # Collect the path of each file.
        for bundle_file in files:
            paths.append(bundle_file.get_path())
        return paths

    def test_follows_linked_files_and_directories(self) -> None:
        """
        Check that linked files and the contents of linked directories are copied, in sorted path order.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            outside: Path = Path(temp) / "outside"
            nested: Path = outside / "sub"
            nested.mkdir(parents=True)
            (nested / "deep.js").write_text("deep")
            (outside / "top.js").write_text("top")
            root: Path = Path(temp) / "root"
            root.mkdir()
            (root / "own.js").write_text("own")
            (root / ".hidden").write_text("hidden")
            (root / "linked").symlink_to(outside, target_is_directory=True)
            (root / "file-link.js").symlink_to(outside / "top.js")
            files: List[BundleFile] = TreeFiles.build(root, "runtime/")
            expected: List[str] = ["runtime/.hidden", "runtime/file-link.js", "runtime/linked/sub/deep.js",
                                   "runtime/linked/top.js", "runtime/own.js"]
            self.assertEqual(self.paths(files), expected)
            self.assertEqual(files[2].get_content(), b"deep")

    def test_the_same_directory_linked_twice_is_copied_twice(self) -> None:
        """
        Check that a directory linked from two places is not mistaken for a loop.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            shared: Path = Path(temp) / "shared"
            shared.mkdir()
            (shared / "a.js").write_text("a")
            root: Path = Path(temp) / "root"
            root.mkdir()
            (root / "one").symlink_to(shared, target_is_directory=True)
            (root / "two").symlink_to(shared, target_is_directory=True)
            files: List[BundleFile] = TreeFiles.build(root, "")
            self.assertEqual(self.paths(files), ["one/a.js", "two/a.js"])

    def test_a_link_loop_is_refused(self) -> None:
        """
        Check that a directory link to an ancestor raises instead of recursing without end.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            root: Path = Path(temp) / "root"
            inner: Path = root / "inner"
            inner.mkdir(parents=True)
            (inner / "back").symlink_to(root, target_is_directory=True)
            with self.assertRaises(ValueError):
                TreeFiles.build(root, "")

    def test_a_broken_link_is_refused(self) -> None:
        """
        Check that a link to nothing raises instead of being skipped.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            root: Path = Path(temp)
            (root / "gone.js").symlink_to(root / "missing.js")
            with self.assertRaises(FileNotFoundError):
                TreeFiles.build(root, "")
