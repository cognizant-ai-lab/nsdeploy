from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from typing import Optional

from nsdeploy.dependency_sources.github_dependency_source import GithubDependencySource
from nsdeploy.dependency_sources.local_dependency_source import LocalDependencySource
from nsdeploy.dependency_sources.mirror_dependency_workspace import MirrorDependencyWorkspace
from nsdeploy.interfaces.dependency_source import DependencySource
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace

DEFAULT_REPO: str = "cognizant-ai-lab/neuro-san-studio"
DEFAULT_REF: str = "main"


class DependencyWorkspaceFactory:
    """Builds the `DependencyWorkspace` through which a build reads dependency files.

    A build needs HOCON includes such as `aaosa.hocon`. The end user should not have to
    clone a repository for them, so by default nsdeploy reads just those files from the
    public GitHub repository and mirrors them into a local directory, which is the pyhocon
    include base. A checkout can still be used,
    for offline work and for development, and is mirrored the same way.

    This class only chooses the dependency source and the directories. Resolving logical
    paths and mirroring belong to the `DependencyWorkspace` implementation.
    """

    @staticmethod
    def local(path: str | Path, cache_dir: Optional[Path] = None) -> DependencyWorkspace:
        """
        Read a local repository checkout. Requested files are copied on every request, so
        edits to the checkout apply to the next build.

        :param path: The local repository checkout.
        :param cache_dir: The mirror directory; defaults to one per checkout under `~/.cache/nsdeploy`.
        :return: The workspace over the checkout.
        """
        path_arg: Path = Path(path)
        checkout: Path = path_arg.resolve()
        checkout_text: str = str(checkout)
        checkout_bytes: bytes = checkout_text.encode("utf-8")
        hasher: Any = hashlib.sha256(checkout_bytes)
        hex_digest: str = hasher.hexdigest()
        digest: str = hex_digest[:12]
        default_cache: Path = Path.home() / ".cache" / "nsdeploy" / f"local_{checkout.name}_{digest}"
        mirror: Path = Path(cache_dir) if cache_dir else default_cache
        source: DependencySource = LocalDependencySource(checkout)
        return DependencyWorkspaceFactory._workspace(source, mirror)

    @staticmethod
    def github(repo: str = DEFAULT_REPO, ref: str = DEFAULT_REF,
               cache_dir: Optional[Path] = None) -> DependencyWorkspace:
        """
        Read a GitHub repository on demand.

        Each workspace asks the repository for its file list once, and reads each file
        it needs from the repository. Nothing but the mirror is kept between builds.

        :param repo: The GitHub repository, as `owner/name`.
        :param ref: The branch, tag or commit to read.
        :param cache_dir: The mirror directory; defaults to one per repository and ref under `~/.cache/nsdeploy`.
        :return: The workspace over the repository.
        """
        home: Path = Path.home()
        mirror_name: str = DependencyWorkspaceFactory._mirror_name(repo, ref)
        default_cache: Path = home / ".cache" / "nsdeploy" / mirror_name
        chosen_mirror: Path = Path(cache_dir) if cache_dir else default_cache
        mirror: Path = chosen_mirror.resolve()
        # No token: a repository is read in processes that run uploaded code, and this
        # source has always read the public repository anonymously.
        source: DependencySource = GithubDependencySource(repo, ref)
        return DependencyWorkspaceFactory._workspace(source, mirror)

    @staticmethod
    def _mirror_name(repo: str, ref: str) -> str:
        """
        Name the default mirror of a repository at a ref, as one path component.

        A ref may contain `/`, and a name built from it as-is would put the mirror of
        `release/feature` inside the mirror of `release`, where that ref's includes
        could reach it. Every character outside a safe set becomes `_`, and a digest
        of the exact repository and ref keeps refs that now read alike apart.

        :param repo: The GitHub repository, as `owner/name`.
        :param ref: The branch, tag or commit.
        :return: The directory name.
        """
        exact: str = f"{repo}@{ref}"
        readable: str = re.sub(r"[^A-Za-z0-9._@-]", "_", exact)
        exact_bytes: bytes = exact.encode("utf-8")
        hasher: Any = hashlib.sha256(exact_bytes)
        hex_digest: str = hasher.hexdigest()
        digest: str = hex_digest[:12]
        # Keep the ASCII directory component within the common 255-byte filesystem limit.
        return f"{readable[:255 - len(digest) - 1]}_{digest}"

    @staticmethod
    def _workspace(source: DependencySource, mirror: Path) -> DependencyWorkspace:
        """
        Serve a build from `source`, mirroring what it needs into `mirror`.

        :param source: Where the dependencies are read from.
        :param mirror: The directory the requested files are mirrored into.
        :return: The workspace.
        """
        # The directory has to exist before anything is materialized, because a build
        # puts it on sys.path and gives it to pyhocon whether or not it holds a file yet.
        mirror.mkdir(parents=True, exist_ok=True)
        return MirrorDependencyWorkspace(source, mirror)
