import os
from pathlib import Path
from pathlib import PurePosixPath
from typing import List
from typing import Set
from typing import Tuple

from nsdeploy.bundle.bundle_file import BundleFile


class TreeFiles:
    """
    Builds bundle files from every regular file of a directory tree, following symbolic links to files and
    directories as `shutil.copytree` does by default.
    """

    @staticmethod
    def build(root: Path, prefix: str) -> List[BundleFile]:
        """
        Build one bundle file for each regular file below a directory.

        :param root: The directory to copy.
        :param prefix: The `/`-separated bundle path under which the tree is placed, e.g. `runtime/`.
        :return: The files, sorted by their path relative to the root.
        :raises FileNotFoundError: If a symbolic link in the file tree points at nothing.
        :raises ValueError: If a linked directory contains itself, so the tree has no end.
        :raises OSError: If a directory of the tree cannot be listed or a file cannot be read.
        """
        found: List[Tuple[PurePosixPath, Path]] = []
        real_root: str = os.path.realpath(root)
        TreeFiles.collect(root, PurePosixPath(), {real_root}, found)
        found.sort()
        files: List[BundleFile] = []
        relative: PurePosixPath
        path: Path
        # Read each collected file into a bundle file below the prefix.
        for relative, path in found:
            content: bytes = path.read_bytes()
            files.append(BundleFile(prefix + relative.as_posix(), content))
        return files

    @staticmethod
    def collect(directory: Path, relative: PurePosixPath, ancestors: Set[str],
                found: List[Tuple[PurePosixPath, Path]]) -> None:
        """
        Collect the regular files below one directory, entering subdirectories and linked directories.

        :param directory: The directory to read.
        :param relative: The path of the directory relative to the root.
        :param ancestors: The real paths of the directory and of every directory above it up to the root.
        :param found: The collected (relative path, path) pairs, extended in place.
        :raises FileNotFoundError: If a symbolic link points at nothing.
        :raises ValueError: If a linked directory is one of its own ancestors.
        :raises OSError: If a directory cannot be listed.
        """
        entry: Path
        # Visit each entry; anything that is neither a file nor a directory, such as a socket, is skipped.
        for entry in directory.iterdir():
            entry_relative: PurePosixPath = relative / entry.name
            if entry.is_dir():
                real_path: str = os.path.realpath(entry)
                if real_path in ancestors:
                    raise ValueError(f"Symbolic link loop in bundle source: {entry} -> {real_path}")
                inner: Set[str] = ancestors | {real_path}
                TreeFiles.collect(entry, entry_relative, inner, found)
            elif entry.is_file():
                found.append((entry_relative, entry))
            elif entry.is_symlink():
                raise FileNotFoundError(f"Broken symbolic link in bundle source: {entry}")
