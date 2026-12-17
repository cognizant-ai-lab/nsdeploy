import json
from pathlib import Path
from typing import Any

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_output import BundleOutput


class BundleWriter:
    """
    Writes a site bundle to its directory. It is the only class that changes the bundle directory.

    Files that the bundle does not name stay, so a regeneration keeps files that a host or an operator added. The
    stale files that the output names are deleted.
    """

    def __init__(self, out_dir: Path) -> None:
        """
        Make a writer for one bundle directory.

        :param out_dir: The bundle directory. It is created when it does not exist.
        """
        self._out_dir: Path = out_dir

    def read_json(self, relative: str) -> Any:
        """
        Read a JSON file that an earlier generation or the runtime left in the bundle directory.

        :param relative: The `/`-separated path relative to the bundle directory.
        :return: The parsed document, or an empty dictionary when the file is missing, unreadable or not JSON.
        """
        path: Path = self._out_dir / relative
        if not path.is_file():
            return {}
        text: str = ""
        try:
            text = path.read_text(encoding="utf-8")
            return json.loads(text)
        except (OSError, ValueError):
            return {}

    def write(self, output: BundleOutput) -> None:
        """
        Delete the stale files of a bundle output, then write its files.

        :param output: The bundle output.
        """
        self._out_dir.mkdir(parents=True, exist_ok=True)
        relative: str
        # Delete each stale file that is still there.
        for relative in output.get_removed_paths():
            stale: Path = self._out_dir / relative
            if stale.is_file():
                stale.unlink()
        bundle_file: BundleFile
        # Write each file, creating its directory first.
        for bundle_file in output.get_files():
            path: Path = self._out_dir / bundle_file.get_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            content: bytes = bundle_file.get_content()
            path.write_bytes(content)
