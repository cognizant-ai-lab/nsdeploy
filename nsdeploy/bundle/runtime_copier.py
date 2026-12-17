from pathlib import Path
from typing import Iterator
from typing import List
from typing import Optional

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
        """
        runtime_dir: Optional[Path] = options.get_runtime_dir()
        chosen_dir: Path = runtime_dir or RuntimeCopier.DEFAULT_RUNTIME_DIR
        source: Path = chosen_dir.resolve()
        ts_package: bool = options.get_ts_package()
        files: List[BundleFile] = []
        tree: Iterator[Path] = source.rglob("*")
        sorted_paths: List[Path] = sorted(tree)
        path: Path
        # Copy each regular file of the runtime tree; the shim replaces index.js.
        for path in sorted_paths:
            relative_path: Path = path.relative_to(source)
            relative: str = relative_path.as_posix()
            file_bytes: bytes = b""
            if path.is_file() and not (ts_package and relative == "index.js"):
                file_bytes = path.read_bytes()
                runtime_file: BundleFile = BundleFile("runtime/" + relative, file_bytes)
                files.append(runtime_file)
        if ts_package:
            shim_file: BundleFile = BundleFile("runtime/index.js", RuntimeCopier.TS_PACKAGE_SHIM)
            files.append(shim_file)
        return files
