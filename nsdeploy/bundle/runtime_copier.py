from pathlib import Path
from typing import List
from typing import Optional

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.tree_files import TreeFiles


class RuntimeCopier:
    """
    Builds the copy of the browser runtime that a static bundle carries below `runtime/`.

    A static host has no launcher to redirect `/runtime/index.js`, so with the TS-package switch on, the bundle's
    `runtime/index.js` is a shim that loads the runtime on the neuro-san TS package instead.
    """

    DEFAULT_RUNTIME_DIR: Path = Path(__file__).resolve().parent.parent / "runtime"
    TS_PACKAGE_SHIM: str = 'export * from "./ts-package/index.js";\n'

    @staticmethod
    def build(options: BundleOptions) -> List[BundleFile]:
        """
        Build the runtime copy.

        :param options: The build options: the runtime directory and the TS-package switch.
        :return: Every file of the runtime directory below `runtime/`, following symbolic links, with the shim as
            `runtime/index.js` when the TS-package switch is on.
        :raises FileNotFoundError: If the runtime directory does not exist.
        :raises NotADirectoryError: If the runtime path is not a directory.
        :raises ValueError: If a linked directory of the runtime tree contains itself.
        :raises OSError: If a directory or file of the runtime tree cannot be read.
        """
        runtime_dir: Optional[Path] = options.get_runtime_dir()
        chosen_dir: Path = runtime_dir or RuntimeCopier.DEFAULT_RUNTIME_DIR
        source: Path = chosen_dir.resolve()
        source.stat()
        if not source.is_dir():
            raise NotADirectoryError(f"Runtime source is not a directory: {source}")
        ts_package: bool = options.get_ts_package()
        tree: List[BundleFile] = TreeFiles.build(source, "runtime/")
        files: List[BundleFile] = []
        bundle_file: BundleFile
        # Keep each file of the runtime tree; the shim replaces index.js.
        for bundle_file in tree:
            is_index: bool = bundle_file.get_path() == "runtime/index.js"
            if not (ts_package and is_index):
                files.append(bundle_file)
        if ts_package:
            shim_file: BundleFile = BundleFile("runtime/index.js", RuntimeCopier.TS_PACKAGE_SHIM)
            files.append(shim_file)
        return files
