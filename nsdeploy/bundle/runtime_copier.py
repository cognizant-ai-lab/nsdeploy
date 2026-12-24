from pathlib import Path
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions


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
        :return: Every file of the runtime directory below `runtime/`, with the shim as `runtime/index.js` when
            the TS-package switch is on.
        :raises FileNotFoundError: If the runtime directory does not exist.
        :raises NotADirectoryError: If the runtime path is not a directory.
        """
        source: Path = (options.get_runtime_dir() or RuntimeCopier.DEFAULT_RUNTIME_DIR).resolve()
        source.stat()
        if not source.is_dir():
            raise NotADirectoryError(f"Runtime source is not a directory: {source}")
        ts_package: bool = options.get_ts_package()
        files: List[BundleFile] = []
        path: Path
        # Copy each regular file of the runtime tree; the shim replaces index.js.
        for path in sorted(source.rglob("*")):
            relative: str = path.relative_to(source).as_posix()
            if path.is_file() and not (ts_package and relative == "index.js"):
                files.append(BundleFile("runtime/" + relative, path.read_bytes()))
        if ts_package:
            files.append(BundleFile("runtime/index.js", RuntimeCopier.TS_PACKAGE_SHIM))
        return files
