from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.bundle_file import BundleFile


class BundleOutput:
    """
    Holds everything that the generation of one site bundle produces, before or after it is written.
    """

    def __init__(self, files: List[BundleFile], removed_paths: List[str], manifest: Dict[str, Any],
                 notes: List[str]) -> None:
        """
        Make the output of a bundle generation.

        :param files: The files of the bundle, in the order they are written.
        :param removed_paths: The paths, relative to the bundle directory, of stale files to delete.
        :param manifest: The manifest document, as written to `agent-manifest.json`.
        :param notes: The report lines for the developer, such as the action setup and its warnings.
        """
        self._files: List[BundleFile] = files
        self._removed_paths: List[str] = removed_paths
        self._manifest: Dict[str, Any] = manifest
        self._notes: List[str] = notes

    def get_files(self) -> List[BundleFile]:
        """
        Return the files of the bundle.

        :return: The files, in the order they are written.
        """
        return self._files

    def get_removed_paths(self) -> List[str]:
        """
        Return the stale files to delete from the bundle directory.

        :return: The paths relative to the bundle directory.
        """
        return self._removed_paths

    def get_manifest(self) -> Dict[str, Any]:
        """
        Return the manifest document.

        :return: The manifest, as written to `agent-manifest.json`.
        """
        return self._manifest

    def get_notes(self) -> List[str]:
        """
        Return the report lines for the developer.

        :return: The notes, without leading indentation.
        """
        return self._notes
