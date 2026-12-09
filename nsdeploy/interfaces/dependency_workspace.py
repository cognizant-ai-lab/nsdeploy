from pathlib import Path
from typing import Optional


class DependencyWorkspace:
    """What a build asks of its dependencies, over whatever `DependencySource` supplies.

    This is the consumer-facing half of the dependency-source abstraction. `resolve.py`
    depends on these methods; it never sees a `DependencySource`, so a build does not know
    or care whether its dependencies come from a checkout, a repository or an archive.

    `include_base` hands back a real directory, which looks like a leak and is not. The
    requirement is not nsdeploy's: **pyhocon resolves `include` lines itself**, by reading
    the filesystem. It cannot be given content, so the files a network includes have to be
    on disk before it parses — which is why `materialize` exists and why it must follow an
    included file's own includes. An implementation that serves content from memory still
    has to write this directory; that is the cost of the library, not of the design.

    Materializing is also what crosses a process boundary. The service resolves in
    process and each deployment child resolves again, so a path, not an object, is what a
    subprocess can be handed.
    """

    def identity(self) -> str:
        """
        Name the dependency source behind this workspace, for build output and failures.

        :return: A short human-readable identity, carrying no credential.
        :raises NotImplementedError: Always; an implementation names its source.
        """
        raise NotImplementedError

    def resolve(self, logical_path: str) -> Optional[str]:
        """
        Find where the dependency source actually keeps a logical path.

        A network asks for `registries/aaosa.hocon`; a source may hold it at
        `<package>/registries/aaosa.hocon` or elsewhere. Resolution is the one piece of
        knowledge that differs per source layout, and the reason a build can name files
        without knowing how the source is arranged.

        :param logical_path: The path an agent network asks for.
        :return: The source's own path for it, or None when it holds no such file.
        :raises NotImplementedError: Always; an implementation resolves its own paths.
        """
        raise NotImplementedError

    def read_text(self, logical_path: str) -> Optional[str]:
        """
        Read one dependency as text, without putting it on disk.

        For everything that is parsed rather than included — a network definition being
        inspected, for example — so that a reader need not materialize to look.

        :param logical_path: The path an agent network asks for.
        :return: The file as UTF-8 text, or None when there is no such file.
        :raises NotImplementedError: Always; an implementation reads its own files.
        :raises UnicodeDecodeError: If the file is not valid UTF-8.
        """
        raise NotImplementedError

    def materialize(self, logical_path: str) -> Optional[Path]:
        """
        Put one dependency under `include_base` at its logical path.

        Needed only where a library reads paths instead of content: a HOCON include.
        The copy is placed at the *logical* path, not the
        source's own, because that is the name the including file uses.

        A file the source no longer holds is removed from the mirror rather than left behind,
        so a stale copy cannot satisfy an include the source has dropped. When the source
        cannot be read at all, an implementation may serve its existing copy, and may answer
        None for a path the source reported missing when it was last read. A source that
        does not exist any more is an error, not a reason to serve old copies.

        :param logical_path: The path an agent network asks for.
        :return: The local path, or None when the source holds no such file.
        :raises NotImplementedError: Always; an implementation owns its mirror.
        :raises FileNotFoundError: If the source itself does not exist.
        :raises OSError: If the source cannot be read and there is no copy, or if the file cannot be written.
        """
        raise NotImplementedError

    def include_base(self) -> Path:
        """
        The directory pyhocon parses a network against.

        Every file a network includes, directly or transitively, must be under here at
        its logical path before parsing starts.

        :return: The include base directory.
        :raises NotImplementedError: Always; an implementation owns its mirror.
        """
        raise NotImplementedError
