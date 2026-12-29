import os
import shutil
from pathlib import Path
from typing import Dict

from nsdeploy.connection.steward_config import StewardConfig


class GoldenSnapshot:
    """
    Reads, writes and collects the golden-output snapshots of generated site bundles.

    A snapshot is a directory below `tests/bundle/golden/<case>` that holds every generated file, so a change to the
    output shows up as an ordinary file diff in review. The copied browser runtime is left out, because it is a copy
    of `nsdeploy/runtime`; a separate test checks the copy. `runtime/index.js` is kept, because a static bundle may
    replace it with the TS-package shim. The manifest lock file is left out too: it only synchronizes concurrent
    writers, and its presence after a build depends on the platform, because the Windows lock removes it on release.

    Set `NSDEPLOY_UPDATE_GOLDEN=1` to rewrite the snapshots from the current output instead of comparing with them.
    """

    GOLDEN_DIR: Path = Path(__file__).resolve().parent / "golden"
    UPDATE_ENV: str = "NSDEPLOY_UPDATE_GOLDEN"
    RUNTIME_DIR: str = "runtime"
    KEPT_RUNTIME_FILE: str = "/runtime/index.js"

    @staticmethod
    def updating() -> bool:
        """
        Report whether the tests rewrite the snapshots rather than compare with them.

        :return: True when NSDEPLOY_UPDATE_GOLDEN is set to 1.
        """
        return os.environ.get(GoldenSnapshot.UPDATE_ENV, "") == "1"

    @staticmethod
    def collect(root: Path) -> Dict[str, bytes]:
        """
        Read every generated file below a directory, except the copied runtime and the manifest lock file.

        :param root: The output directory.
        :return: The file contents by `/`-separated path relative to `root`.
        """
        files: Dict[str, bytes] = {}
        path: Path
        # Read each regular file of the output tree.
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.name == StewardConfig.MANIFEST_LOCK_NAME:
                continue
            relative: str = path.relative_to(root).as_posix()
            in_runtime: bool = GoldenSnapshot.RUNTIME_DIR in path.relative_to(root).parts[:-1]
            if in_runtime and not relative.endswith(GoldenSnapshot.KEPT_RUNTIME_FILE):
                continue
            files[relative] = path.read_bytes()
        return files

    @staticmethod
    def read(case: str) -> Dict[str, bytes]:
        """
        Read the snapshot of one case.

        :param case: The case name.
        :return: The snapshot files by relative path, or an empty dictionary when there is no snapshot.
        """
        case_dir: Path = GoldenSnapshot.GOLDEN_DIR / case
        if not case_dir.is_dir():
            return {}
        return GoldenSnapshot.collect(case_dir)

    @staticmethod
    def write(case: str, files: Dict[str, bytes]) -> None:
        """
        Replace the snapshot of one case.

        :param case: The case name.
        :param files: The file contents by relative path.
        """
        case_dir: Path = GoldenSnapshot.GOLDEN_DIR / case
        if case_dir.exists():
            shutil.rmtree(case_dir)
        relative: str
        content: bytes
        # Write each file below the case directory.
        for relative, content in files.items():
            target: Path = case_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
