import filecmp
import tempfile
import unittest
from pathlib import Path
from typing import Dict
from typing import List

from nsdeploy.bundle.runtime_copier import RuntimeCopier
from tests.bundle.bundle_cases import BundleCases
from tests.bundle.golden_snapshot import GoldenSnapshot


class TestBundleGoldenOutput(unittest.TestCase):
    """
    Compares every file of generated site bundles with checked-in snapshots.

    These tests guard the refactoring of `nsdeploy/generate.py` into the `nsdeploy/bundle` package: the refactoring
    must not change a single output byte. See docs/tests.md. When an output change is intended, regenerate the
    snapshots and review their diff:

        NSDEPLOY_UPDATE_GOLDEN=1 pytest tests/bundle/test_bundle_golden_output.py
    """

    maxDiff = None

    def check(self, case: str) -> None:
        """
        Generate one case and compare its files with the snapshot, or rewrite the snapshot when updating.

        :param case: The case name.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            root: Path = Path(temp)
            BundleCases.build(case, root)
            actual: Dict[str, bytes] = GoldenSnapshot.collect(root)
        if GoldenSnapshot.updating():
            GoldenSnapshot.write(case, actual)
            return
        expected: Dict[str, bytes] = GoldenSnapshot.read(case)
        self.assertTrue(expected, f"No snapshot for {case}; run with {GoldenSnapshot.UPDATE_ENV}=1 to create it.")
        self.assertEqual(sorted(actual), sorted(expected), f"The files of {case} differ from the snapshot.")
        relative: str
        # Compare each file; decode on a mismatch so that the failure shows a readable diff.
        for relative in sorted(expected):
            if actual.get(relative) != expected.get(relative):
                self.assertEqual(actual.get(relative, b"").decode("utf-8", "replace"),
                                 expected.get(relative, b"").decode("utf-8", "replace"),
                                 f"{case}/{relative} differs from the snapshot.")

    def test_static_basic(self) -> None:
        """
        Check a static bundle of a basic network with no site URL, so that it can be hosted anywhere.
        """
        self.check("static_basic")

    def test_static_full(self) -> None:
        """
        Check a static bundle under a site path, with every kind of tool reference, links, actions and a theme.
        """
        self.check("static_full")

    def test_static_no_cruse_mock_llm(self) -> None:
        """
        Check a static bundle without CRUSE, with the mock LLM and without the TS-package runtime shim.
        """
        self.check("static_no_cruse_mock_llm")

    def test_served_basic(self) -> None:
        """
        Check a served site of a basic network, including its private steward and steward manifest.
        """
        self.check("served_basic")

    def test_served_full(self) -> None:
        """
        Check a served site with every kind of tool reference, links, actions and a theme.
        """
        self.check("served_full")

    def test_static_bundles_copy_the_runtime(self) -> None:
        """
        Check that a static bundle holds an exact copy of the browser runtime, apart from the TS-package shim.
        """
        case: str
        # Build each static case and compare its runtime directory with the source runtime.
        for case in BundleCases.STATIC_CASES:
            temp: str
            with tempfile.TemporaryDirectory() as temp:
                out_dir: Path = BundleCases.build(case, Path(temp))
                copied: List[str] = self.relative_files(out_dir / "runtime")
                self.assertEqual(copied, self.relative_files(RuntimeCopier.DEFAULT_RUNTIME_DIR), case)
                relative: str
                # Compare each copied file except index.js, which the golden snapshot covers.
                for relative in copied:
                    if relative == "index.js":
                        continue
                    source: Path = RuntimeCopier.DEFAULT_RUNTIME_DIR / relative
                    same: bool = filecmp.cmp(out_dir / "runtime" / relative, source, shallow=False)
                    self.assertTrue(same, f"{case}: runtime/{relative} is not a copy of the source.")

    def test_generation_is_repeatable(self) -> None:
        """
        Check that generating the same case twice gives the same files, so the snapshots are stable.
        """
        case: str
        # Build each case twice in separate directories and compare the outputs.
        for case in BundleCases.all_cases():
            first: str
            second: str
            with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
                BundleCases.build(case, Path(first))
                BundleCases.build(case, Path(second))
                self.assertEqual(GoldenSnapshot.collect(Path(first)), GoldenSnapshot.collect(Path(second)), case)

    @staticmethod
    def relative_files(root: Path) -> List[str]:
        """
        List the files below a directory.

        :param root: The directory.
        :return: The sorted `/`-separated paths relative to `root`.
        """
        files: List[str] = []
        path: Path
        # Collect each regular file of the tree.
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files.append(path.relative_to(root).as_posix())
        return files
