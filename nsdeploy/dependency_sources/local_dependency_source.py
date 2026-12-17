import logging
import os
from pathlib import Path
from typing import List
from typing import Optional
from typing import Tuple

from typing_extensions import override

from nsdeploy.interfaces.dependency_source import DependencySource


class LocalDependencySource(DependencySource):
    """A dependency source that is already a directory on this machine.

    Reads the checkout in place and copies nothing: a workspace materializes what a
    build needs, and until then an edit in the checkout is visible to the next
    `read`. That is the property a developer wants from a local checkout — change a
    HOCON, build again, see the change — and it is why this class holds no state
    beyond the memoized file list.

    Nothing here knows about mirrors, include bases or `sys.path`. Those belong to
    the workspace, which is written once over any `DependencySource`.
    """

    # Named after the module, so logging configuration that names the module still applies.
    LOGGER: logging.Logger = logging.getLogger(__name__)

    # Directories of a checkout that hold no dependencies: a virtualenv, installed
    # packages and compiled caches. Listing them would be slow and would offer a build
    # files it must never resolve an include to. Hidden directories are skipped too,
    # which is what keeps `.git` out of the listing.
    SKIPPED_DIRS: Tuple[str, ...] = ("venv", ".venv", "node_modules", "__pycache__")

    def __init__(self, checkout: str | Path) -> None:
        """
        Read the dependencies at `checkout`.

        :param checkout: The local checkout directory.
        """
        checkout_path: Path = Path(checkout)
        self._checkout: Path = checkout_path.resolve()
        self._paths: Optional[List[str]] = None

    @override
    def identity(self) -> str:
        """
        Name this checkout for build output.

        :return: The checkout's absolute path.
        """
        return str(self._checkout)

    @override
    def revision(self) -> str:
        """
        Report the checked-out commit, when the directory is a git working tree.

        Best effort and deliberately shallow: `.git/HEAD` is read directly rather
        than shelling out to git, because this runs inside a build and must not
        depend on a git binary being installed. A directory that is not a working
        tree is still a valid source, so that case is an empty revision rather than
        an error.

        A working tree also has uncommitted edits, which this cannot see. The value
        therefore identifies what was committed, not exactly what was read.

        Both files are checked for containment first. The name of the second one comes
        from the contents of the first, so a checkout carrying `ref: ../../secret`
        would otherwise make the revision of a source the contents of a file beside it.
        A symbolic link out of the checkout is refused the same way, because `_inside`
        resolves before it compares.

        :return: The commit id, or an empty string when it cannot be determined.
        """
        pointer: str = self._read_inside(self._checkout / ".git" / "HEAD")
        if not pointer.startswith("ref:"):
            # Detached HEAD holds the commit id itself, and an unreadable or absent
            # HEAD reads as empty, which is the same answer as a plain directory.
            return pointer
        parts: Tuple[str, str, str] = pointer.partition("ref:")
        after_ref: str = parts[2]
        reference: str = after_ref.strip()
        if not reference:
            return ""
        # A ref with no file of its own is a packed one, which resolving properly
        # would mean parsing packed-refs. That reads as empty here.
        return self._read_inside(self._checkout / ".git" / reference)

    def _read_inside(self, target: Path) -> str:
        """
        Read one file of the checkout as stripped text, refusing one outside it.

        :param target: The file to read.
        :return: The contents, or an empty string when it is unreadable or outside.
        """
        if not self._inside(target):
            return ""
        text: str = ""
        try:
            text = target.read_text(encoding="utf-8")
            return text.strip()
        except OSError:
            return ""

    def _skip_unreadable(self, error: OSError) -> None:
        """
        Skip a folder of the checkout that cannot be listed, unless it is the checkout itself.

        One unreadable folder, such as a root-owned volume, should not stop every include.
        An unreadable checkout would list as empty and hide the real problem, so it still fails.

        :param error: The error `os.walk` met while listing a folder.
        :raises OSError: If the checkout folder itself cannot be listed.
        """
        if error.filename is None or Path(error.filename).resolve() == self._checkout:
            raise error
        LocalDependencySource.LOGGER.warning("skipping a folder of %s that cannot be listed: %s",
                                             self._checkout, error)

    @override
    def list_paths(self) -> List[str]:
        """
        Every file in the checkout, as `/`-separated paths relative to its root.

        A folder inside the checkout that cannot be listed is skipped with a warning.

        :return: The file paths.
        :raises FileNotFoundError: If the checkout is not a directory.
        :raises OSError: If the checkout folder itself cannot be listed.
        """
        if self._paths is not None:
            return self._paths
        if not self._checkout.is_dir():
            raise FileNotFoundError(f"dependency checkout not found: {self._checkout}")
        found: List[str] = []
        directory: str
        dir_names: List[str]
        file_names: List[str]
        # Walk the checkout, pruning the directories that hold no dependencies.
        for directory, dir_names, file_names in os.walk(self._checkout, onerror=self._skip_unreadable):
            kept: List[str] = []
            # Keep only the subdirectories a build could resolve a path into.
            for dir_name in dir_names:
                if not dir_name.startswith(".") and dir_name not in LocalDependencySource.SKIPPED_DIRS:
                    kept.append(dir_name)
            # Assigned in place, which is how os.walk is told not to descend.
            dir_names[:] = kept
            directory_path: Path = Path(directory)
            relative: Path = directory_path.relative_to(self._checkout)
            # Record each file by its path relative to the checkout.
            for file_name in file_names:
                file_path: Path = relative / file_name
                posix_path: str = file_path.as_posix()
                found.append(posix_path)
        self._paths = found
        return self._paths

    @override
    def read(self, path: str) -> Optional[bytes]:
        """
        Read one file of the checkout.

        :param path: A path exactly as `list_paths` returned it.
        :return: The file's bytes, or None when the checkout has no such file.
        :raises OSError: If the file exists but cannot be read.
        """
        target: Path = self._checkout / path
        if not self._inside(target):
            return None
        if not target.is_file():
            return None
        return target.read_bytes()

    def _inside(self, target: Path) -> bool:
        """
        Report whether a path stays within the checkout.

        `list_paths` only ever reports paths inside it, but `read` takes a string
        from a caller, and a source must not become a way to read the rest of the
        filesystem. A symbolic link out of the checkout is refused for the same
        reason, which `resolve()` is what detects.

        :param target: The path to test.
        :return: True when the path is inside the checkout.
        """
        resolved: Optional[Path] = None
        try:
            resolved = target.resolve()
            return resolved.is_relative_to(self._checkout)
        except OSError:
            return False
