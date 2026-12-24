import tempfile
import unittest
from pathlib import Path
from typing import Dict

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.runtime_copier import RuntimeCopier


class TestRuntimeCopier(unittest.TestCase):
    """
    Tests the copy of the browser runtime in a static bundle.
    """

    @staticmethod
    def copy(runtime: Path, ts_package: bool) -> Dict[str, bytes]:
        """
        Build the runtime copy and index it by path.

        :param runtime: The runtime directory.
        :param ts_package: The TS-package switch.
        :return: The file contents by bundle path.
        """
        contents: Dict[str, bytes] = {}
        bundle_file: BundleFile
        # Index the files by path.
        for bundle_file in RuntimeCopier.build(BundleOptions(runtime_dir=runtime, ts_package=ts_package)):
            contents[bundle_file.get_path()] = bundle_file.get_content()
        return contents

    def test_copies_the_runtime_and_shims_index_js(self) -> None:
        """
        Check that every runtime file is copied below `runtime/`, and that the TS-package switch replaces index.js.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            runtime: Path = Path(temp)
            (runtime / "ts-package").mkdir()
            (runtime / "index.js").write_text("// original\n")
            (runtime / "ts-package" / "index.js").write_text("// package\n")
            self.assertEqual(self.copy(runtime, True), {
                "runtime/ts-package/index.js": b"// package\n",
                "runtime/index.js": RuntimeCopier.TS_PACKAGE_SHIM.encode("utf-8")})
            self.assertEqual(self.copy(runtime, False), {
                "runtime/index.js": b"// original\n", "runtime/ts-package/index.js": b"// package\n"})

    def test_default_runtime_is_the_packaged_one(self) -> None:
        """
        Check that the default runtime directory is the runtime packaged with nsdeploy.
        """
        self.assertTrue((RuntimeCopier.DEFAULT_RUNTIME_DIR / "sandbox-worker.js").is_file())

    def test_follows_a_linked_ts_package_directory(self) -> None:
        """
        Check that a runtime whose `ts-package/` is a symbolic link carries the linked files that the shim loads.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            package: Path = Path(temp) / "package"
            package.mkdir()
            (package / "index.js").write_text("// package\n")
            runtime: Path = Path(temp) / "runtime"
            runtime.mkdir()
            (runtime / "index.js").write_text("// original\n")
            (runtime / "ts-package").symlink_to(package, target_is_directory=True)
            contents: Dict[str, bytes] = self.copy(runtime, True)
            self.assertEqual(contents.get("runtime/ts-package/index.js"), b"// package\n")
            self.assertEqual(contents.get("runtime/index.js"), RuntimeCopier.TS_PACKAGE_SHIM.encode("utf-8"))
