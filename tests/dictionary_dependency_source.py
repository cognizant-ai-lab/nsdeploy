from typing import Dict
from typing import List
from typing import Optional

from typing_extensions import override

from nsdeploy.interfaces.dependency_source import DependencySource


class DictionaryDependencySource(DependencySource):
    """A dependency source held in a dictionary, for tests of code that reads a `DependencySource`.

    A workspace driven by this reads nothing but its content source, so a test can
    state a layout outright instead of building one on disk. It counts the listings
    it was asked for, and can be set to fail them: `broken` like an unreachable source,
    `gone` like a source that does not exist any more.
    """

    def __init__(self, files: Dict[str, bytes]) -> None:
        """
        Hold a source made of `files`.

        :param files: The file content, by the source's own path.
        """
        self.files: Dict[str, bytes] = files
        self.listings: int = 0
        self.broken: bool = False
        self.gone: bool = False

    @override
    def identity(self) -> str:
        """
        Name this source.

        :return: A fixed name.
        """
        return "fake:source"

    @override
    def revision(self) -> str:
        """
        Report the version of this source.

        :return: A fixed revision.
        """
        return "r1"

    @override
    def list_paths(self) -> List[str]:
        """
        List the files held, and count the call.

        :return: The paths held.
        :raises FileNotFoundError: When this source is set to be gone.
        :raises OSError: When this source is set to fail.
        """
        self.listings += 1
        if self.gone:
            raise FileNotFoundError("no such source")
        if self.broken:
            raise OSError("cannot list")
        return list(self.files.keys())

    @override
    def read(self, path: str) -> Optional[bytes]:
        """
        Read one file.

        :param path: A path exactly as `list_paths` returned it.
        :return: The file's bytes, or None when there is no such file.
        """
        return self.files.get(path)
