import hashlib
import logging
import os
import tempfile
from pathlib import Path
from typing import List
from typing import Optional

from typing_extensions import override

from nsdeploy.interfaces.dependency_layout import DependencyLayout
from nsdeploy.interfaces.dependency_source import DependencySource
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace


class MirrorDependencyWorkspace(DependencyWorkspace):
    """A workspace that answers from one `DependencySource`, copying to disk on demand.

    *Mirror* is this repo's word for the local directory a build reads its dependencies
    from: a copy of each file the build asked for, written at the path the build asked
    for it by. It is not a copy of the dependency source — only what was requested is
    there, so it fills up as a build follows its includes. `DependencyWorkspaceFactory`
    and the `DependencyWorkspace` contract use the word the same way.

    Written once over any dependency source: a checkout, a repository, an archive, a
    dictionary. The source is the only place content comes from, and this class never
    reads a file by any other route — which is what makes "where the dependencies live" a
    constructor argument rather than a branch in the build. The exception is a source
    that cannot be read at all. Then `materialize` serves the mirror's own copy, or answers
    None for a path the source reported missing when it was last read. Those paths are
    recorded in a hidden folder inside the mirror that a network cannot name.

    The mirror holds a file at the *logical* path a network asked for, not at the
    source's own. That is deliberate: an included file names its siblings the way the
    network does, so pyhocon has to find them under the names the network uses, not
    under wherever the source happens to keep them.

    The mirror directory is required rather than defaulted. A default under the
    invoking user's home is convenient exactly until two things share it — a test
    suite and a developer's real builds, or two services with different content —
    and then it is a bug that only shows up as a stale file.
    """

    # Named after the module, so logging configuration that names the module still applies.
    LOGGER: logging.Logger = logging.getLogger(__name__)

    # A hidden folder inside the mirror with one empty file for each path the source reported
    # missing. An offline build reads it to answer those paths the way the online build did.
    # Each file is named by a hash of its path, so a path and a folder of it do not clash.
    MISSING_DIR: str = ".nsdeploy-missing"

    def __init__(self, source: DependencySource, mirror: Path) -> None:
        """
        Serve a build from `source`, materializing what it needs into `mirror`.

        :param source: The only source of file content for this workspace.
        :param mirror: The directory that materialized files are written into.
        """
        self._source: DependencySource = source
        self._mirror: Path = Path(mirror)
        self._paths: Optional[List[str]] = None
        self._failure: Optional[OSError] = None

    @override
    def identity(self) -> str:
        """
        Name the dependency source behind this workspace.

        :return: The dependency source's identity.
        """
        return self._source.identity()

    @override
    def include_base(self) -> Path:
        """
        The directory pyhocon parses a network against.

        :return: The mirror directory.
        """
        return self._mirror

    @override
    def import_root(self) -> Path:
        """
        The directory to put on `sys.path` so coded tools can be imported.

        The same directory as the include base today, because a coded tool is found
        under `coded_tools/` inside the mirror. They are separate methods because the
        two requirements are separate: one is pyhocon's, one is Python's.

        :return: The mirror directory.
        """
        return self._mirror

    @override
    def resolve(self, logical_path: str) -> Optional[str]:
        """
        Find where the dependency source actually keeps a logical path.

        An exact match wins. Otherwise the shortest path ending with the logical
        path, then the shortest with the same file name — shortest because the least
        nested copy is the canonical one, and a source that vendors a second copy
        deeper in its tree should not shadow it.

        :param logical_path: The path an agent network asks for.
        :return: The source's own path for it, or None when it holds no such file.
        :raises OSError: If the listing cannot be read.
        """
        paths: List[str] = self._load()
        if logical_path in paths:
            return logical_path
        base: str = logical_path.rsplit("/", 1)[-1]
        under: List[str] = []
        named: List[str] = []
        # One pass, collecting both kinds of near match.
        for path in paths:
            if path.endswith("/" + logical_path):
                under.append(path)
            if path == base or path.endswith("/" + base):
                named.append(path)
        candidates: List[str] = under or named
        if not candidates:
            return None
        return min(candidates, key=len)

    @override
    def read_text(self, logical_path: str) -> Optional[str]:
        """
        Read one file as text, without putting it on disk.

        :param logical_path: The path an agent network asks for.
        :return: The file as UTF-8 text, or None when there is no such file.
        :raises OSError: If the listing or the file cannot be read.
        :raises UnicodeDecodeError: If the file is not valid UTF-8.
        """
        raw: Optional[bytes] = self._read_bytes(logical_path)
        if raw is None:
            return None
        return raw.decode("utf-8")

    @override
    def materialize(self, logical_path: str) -> Optional[Path]:
        """
        Put one file under the mirror at its logical path.

        A file the source no longer holds is removed from the mirror rather than
        left behind, so a copy from an earlier build cannot satisfy an include the
        source has dropped.

        A mirror file that already holds the same bytes is not written again, so a
        pre-seeded mirror on a read-only filesystem still serves a build.

        When the source cannot be read at all, a file an earlier build left in the
        mirror is served as it is, and a path the source reported missing when it was last
        read is answered with None again. These are the only answers that do not come from
        the source. An unreachable source cannot say a file was dropped, and failing the
        build instead would make every offline or rate-limited build fail. A source that
        does not exist any more, such as a deleted checkout or branch, is still an error.

        :param logical_path: The path an agent network asks for.
        :return: The local path, or None when the source holds no such file.
        :raises FileNotFoundError: If the source itself does not exist.
        :raises OSError: If the source cannot be read and the mirror has no answer for the
                         path, or if the file cannot be written.
        """
        target: Path = self._mirror / logical_path
        if not self._inside(target):
            return None
        raw: Optional[bytes] = None
        try:
            raw = self._read_bytes(logical_path)
        except OSError as exception:
            # A source that does not exist is an error, not a reason to serve old copies.
            if isinstance(self._failure, FileNotFoundError):
                raise
            if target.is_file() and not target.is_symlink():
                MirrorDependencyWorkspace.LOGGER.warning("cannot read %s from %s (%s); using the mirrored copy",
                                                         logical_path, self._source.identity(), exception)
                return target
            # A record answers only when the listing failed. A path the listing holds is not missing.
            if self._failure is not None and self._was_missing(target):
                MirrorDependencyWorkspace.LOGGER.warning("cannot read %s from %s (%s); it was missing when the "
                                                         "source was last read", logical_path,
                                                         self._source.identity(), exception)
                return None
            raise
        if raw is None:
            # Only a stale file goes. A directory at this path holds other files' copies.
            if target.is_symlink() or target.is_file():
                target.unlink(missing_ok=True)
            self._remember_missing(target)
            return None
        self._forget_missing(target)
        if MirrorDependencyWorkspace._holds(target, raw):
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        self._write(target, raw)
        return target

    @override
    def ensure_coded_tool(self, module_file: str) -> bool:
        """
        Make one coded-tool module importable under the import root.

        More than materializing it: Python imports a module through its package, so
        the package marker is written whether or not the tool itself is found. An
        empty `coded_tools` package is harmless; a module without one is unreachable.

        :param module_file: The module's file name, such as `web_fetch.py`.
        :return: True when the module is importable, False when there is no such tool.
        :raises OSError: If the module cannot be written.
        """
        marker: Path = self._mirror / DependencyLayout.CODED_TOOLS / "__init__.py"
        if not self._inside(marker):
            return False
        if not marker.exists():
            marker.parent.mkdir(parents=True, exist_ok=True)
            self._write(marker, b"")
        return self.materialize(DependencyLayout.coded_tool_path(module_file)) is not None

    def _load(self) -> List[str]:
        """
        The file listing, asked of the source once per workspace.

        A failure is asked once too. A build resolves many paths, and against a source
        that cannot be reached each further attempt only waits out another timeout
        before failing the same way. The next build makes a new workspace, which asks again.

        :return: The paths the source holds.
        :raises FileNotFoundError: If the source itself does not exist.
        :raises OSError: If the listing cannot be read.
        """
        if self._failure is not None:
            message: str = f"cannot list {self._source.identity()}: {self._failure}"
            # Keep the type for a missing source, so every call of the build reports it as missing.
            if isinstance(self._failure, FileNotFoundError):
                raise FileNotFoundError(message) from self._failure
            raise OSError(message) from self._failure
        if self._paths is None:
            try:
                self._paths = self._source.list_paths()
            except OSError as exception:
                self._failure = exception
                raise
        return self._paths

    def _read_bytes(self, logical_path: str) -> Optional[bytes]:
        """
        Resolve a logical path and read it from the source.

        :param logical_path: The path an agent network asks for.
        :return: The file's bytes, or None when the source holds no such file.
        :raises OSError: If the listing or the file cannot be read.
        """
        upstream: Optional[str] = self.resolve(logical_path)
        if upstream is None:
            return None
        return self._source.read(upstream)

    def _inside(self, target: Path) -> bool:
        """
        Report whether a path stays within the mirror.

        A logical path comes from a network's own `include` lines, so it is input: a
        `..` in one must not let a build write outside the directory it was given. The
        hidden folder of missing paths counts as outside, so a network cannot name it.

        :param target: The path to test.
        :return: True when the path is inside the mirror and outside the hidden folder.
        """
        try:
            resolved: Path = target.resolve()
            mirror: Path = self._mirror.resolve()
        except OSError:
            return False
        if resolved.is_relative_to(mirror / MirrorDependencyWorkspace.MISSING_DIR):
            return False
        return resolved.is_relative_to(mirror)

    def _marker(self, target: Path) -> Path:
        """
        Name the empty file that records a mirror path as missing from the source.

        The name is a hash of the path relative to the mirror, so every record sits directly in
        the hidden folder. The path is resolved first, so two spellings of it share one record.

        :param target: A mirror path that `_inside` accepted.
        :return: The record's path inside the hidden folder.
        :raises OSError: If the path cannot be resolved.
        """
        mirror: Path = self._mirror.resolve()
        relative: str = target.resolve().relative_to(mirror).as_posix()
        name: str = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        return mirror / MirrorDependencyWorkspace.MISSING_DIR / name

    def _remember_missing(self, target: Path) -> None:
        """
        Record that the source holds no file for a mirror path, so an offline build answers the same.

        Best effort: a mirror on a read-only filesystem still serves a build, without the record.

        :param target: The mirror path that the source has no file for.
        """
        try:
            marker: Path = self._marker(target)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch(exist_ok=True)
        except OSError as exception:
            MirrorDependencyWorkspace.LOGGER.warning("cannot record that %s is missing from %s: %s",
                                                     target, self._source.identity(), exception)

    def _forget_missing(self, target: Path) -> None:
        """
        Drop the record for a mirror path that the source holds again.

        :param target: The mirror path that the source has a file for.
        """
        try:
            marker: Path = self._marker(target)
            if marker.is_file():
                marker.unlink()
        except OSError as exception:
            MirrorDependencyWorkspace.LOGGER.warning("cannot clear the missing record for %s: %s", target, exception)

    def _was_missing(self, target: Path) -> bool:
        """
        Report whether the source held no file for a mirror path when it was last read.

        :param target: The mirror path to check.
        :return: True when a record says the source reported it missing.
        """
        try:
            return self._marker(target).is_file()
        except OSError:
            return False

    @staticmethod
    def _holds(target: Path, raw: bytes) -> bool:
        """
        Report whether a mirror file already holds exactly these bytes.

        A link is never taken as holding them, so it is replaced by a regular file.

        :param target: The mirror path.
        :param raw: The bytes the file should hold.
        :return: True when the file can be served as it is.
        """
        if target.is_symlink() or not target.is_file():
            return False
        try:
            return target.read_bytes() == raw
        except OSError:
            # An unreadable copy is replaced, which is what a missing one gets.
            return False

    @staticmethod
    def _write(target: Path, raw: bytes) -> None:
        """
        Write a file so that no reader ever sees it half-written.

        Builds share a mirror and run at the same time, so a plain write could be
        read by pyhocon mid-way through. The replace is atomic, and the temporary
        name is unique per writer, so two builds materializing one file cannot
        replace each other's partial copy.

        :param target: Where the file belongs.
        :param raw: The bytes to write.
        :raises OSError: If the file cannot be written.
        """
        handle, partial = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
            os.replace(partial, target)
        except OSError:
            Path(partial).unlink(missing_ok=True)
            raise
