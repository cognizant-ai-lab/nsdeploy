import http.client
import json
import shutil
import tempfile
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from pathlib import Path
from typing import Any
from typing import List
from typing import Optional
from unittest import mock

import nsdeploy.dependency_sources.github_dependency_source as github_module
from nsdeploy.dependency_sources.github_dependency_source import GithubDependencySource
from nsdeploy.dependency_workspace_factory import DependencyWorkspaceFactory
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace
from tests.fake_http_response import FakeHttpResponse


# pylint: disable-next=too-many-public-methods  # one test per behaviour of the two factories
class TestDependencyWorkspaceFactory(unittest.TestCase):
    """
    Tests the workspaces that `DependencyWorkspaceFactory` builds.

    `local` builds a workspace in which a local checkout is mirrored at the logical paths
    a build asks for. `github` builds one in which a repository is mirrored the same way,
    and a build that cannot reach the repository is served from the mirror.
    """

    REPO: str = "cognizant-ai-lab/neuro-san-studio"

    def setUp(self) -> None:
        """
        Create a checkout laid out like neuro-san-source with a workspace over it, and a
        workspace over the repository with an empty mirror.

        The repository mirror sits in a test-owned parent, because a test writes a file
        next to it.
        """
        self.checkout: Path = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.checkout)
        self.local_mirror: Path = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.local_mirror)
        self.write("neuro_san_studio/toolbox/toolbox_info.hocon", "{}")
        self.write("neuro_san_studio/registries/basic.hocon", "{}")
        self.write("registries/aaosa.hocon", "{}")
        self.write("venv/lib/registries/only_in_venv.hocon", "")
        self.write("escape.txt", "")
        self.local: DependencyWorkspace = DependencyWorkspaceFactory.local(self.checkout, cache_dir=self.local_mirror)
        parent: Path = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, parent)
        self.github_mirror: Path = parent / "mirror"
        self.github: DependencyWorkspace = DependencyWorkspaceFactory.github(self.REPO, "main",
                                                                             cache_dir=self.github_mirror)

    def write(self, rel_path: str, text: str) -> None:
        """
        Write a file into the checkout.

        :param rel_path: The file path relative to the checkout
        :param text: The file contents
        """
        path: Path = self.checkout / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_local_keeps_exact_paths(self) -> None:
        """
        Tests that a file at its logical path is mirrored at the same path.
        """
        expected: Path = self.local_mirror / "registries" / "aaosa.hocon"
        self.assertEqual(self.local.materialize("registries/aaosa.hocon"), expected)

    def test_local_finds_file_by_suffix(self) -> None:
        """
        Tests that a file under a package directory is mirrored at its logical path.
        """
        path: Path = self.local.materialize("toolbox/toolbox_info.hocon")
        self.assertEqual(path, self.local_mirror / "toolbox" / "toolbox_info.hocon")
        self.assertEqual(path.read_text(encoding="utf-8"), "{}")

    def test_local_copies_current_contents(self) -> None:
        """
        Tests that an edit to the checkout reaches the mirror on the next request.
        """
        self.local.materialize("registries/basic.hocon")
        self.write("neuro_san_studio/registries/basic.hocon", "{a: 2}")
        self.local.materialize("registries/basic.hocon")
        mirrored: Path = self.local_mirror / "registries" / "basic.hocon"
        self.assertEqual(mirrored.read_text(encoding="utf-8"), "{a: 2}")

    def test_local_skips_virtualenv(self) -> None:
        """
        Tests that files in a virtualenv of the checkout are not dependencies.
        """
        self.assertIsNone(self.local.materialize("registries/only_in_venv.hocon"))

    def test_local_rejects_path_outside_root(self) -> None:
        """
        Tests that a logical path cannot write outside the mirror directory.
        """
        self.assertIsNone(self.local.materialize("../escape.txt"))

    def test_local_returns_none_for_unknown_file(self) -> None:
        """
        Tests that a file the checkout does not have is reported as unavailable.
        """
        self.assertIsNone(self.local.materialize("toolbox/missing.hocon"))

    def test_local_drops_deleted_file(self) -> None:
        """
        Tests that a file deleted from the checkout is also removed from the mirror.
        """
        self.local.materialize("registries/aaosa.hocon")
        (self.checkout / "registries" / "aaosa.hocon").unlink()
        later: DependencyWorkspace = DependencyWorkspaceFactory.local(self.checkout, cache_dir=self.local_mirror)
        self.assertIsNone(later.materialize("registries/aaosa.hocon"))
        self.assertFalse((self.local_mirror / "registries" / "aaosa.hocon").exists())

    def test_local_concurrent_ensure_shares_mirror(self) -> None:
        """
        Tests that builds in several threads can mirror the same file at the same time.
        """
        workspaces: List[DependencyWorkspace] = []
        # Give each thread its own workspace, as each build creates one.
        for _ in range(16):  # type: int
            workspaces.append(DependencyWorkspaceFactory.local(self.checkout, cache_dir=self.local_mirror))
        with ThreadPoolExecutor(max_workers=16) as pool:
            results: List[Optional[Path]] = list(pool.map(self.ensure_toolbox, workspaces))
        # Every thread gets the mirrored file.
        for result in results:  # type: Optional[Path]
            self.assertEqual(result, self.local_mirror / "toolbox" / "toolbox_info.hocon")
        self.assertEqual(list(self.local_mirror.glob("toolbox/.*")), [])

    @staticmethod
    def ensure_toolbox(workspace: DependencyWorkspace) -> Optional[Path]:
        """
        Mirror the source catalogue through one workspace.

        :param workspace: The workspace to use
        :return: The mirrored path
        """
        return workspace.materialize("toolbox/toolbox_info.hocon")

    @staticmethod
    def repository(paths: List[str], raw: bytes = b"{}") -> Any:
        """
        Answer every repository call from the test, so no test reaches the network.

        All three calls are replaced together, because an unpatched one is a real
        request to GitHub.

        :param paths: What the repository lists.
        :param raw: What every file read returns.
        :return: The patch to use as a context manager.
        """
        return mock.patch.multiple(GithubDependencySource,
                                   list_paths=mock.MagicMock(return_value=paths),
                                   read=mock.MagicMock(return_value=raw),
                                   revision=mock.MagicMock(return_value="sha"))

    @staticmethod
    def offline_repository() -> Any:
        """
        Fail every repository call the way an unreachable network does.

        :return: The patch to use as a context manager.
        """
        return mock.patch.multiple(GithubDependencySource,
                                   list_paths=mock.MagicMock(side_effect=OSError("offline")),
                                   read=mock.MagicMock(side_effect=OSError("offline")),
                                   revision=mock.MagicMock(side_effect=OSError("offline")))

    def test_github_mirrors_a_repository_file_at_its_logical_path(self) -> None:
        """
        Tests that a file under the repository's package directory is mirrored at the
        path the including file names.
        """
        with self.repository(["neuro_san_studio/registries/aaosa.hocon"]):
            path: Optional[Path] = self.github.materialize("registries/aaosa.hocon")
        self.assertEqual(path, self.github_mirror / "registries" / "aaosa.hocon")
        self.assertEqual(path.read_text(encoding="utf-8"), "{}")

    def test_github_downloads_each_file_once_per_build(self) -> None:
        """
        Tests that a repeated include uses the same downloaded bytes even if the
        mirror is removed, and that a new build fetches fresh bytes.
        """
        upstream: str = "neuro_san_studio/registries/aaosa.hocon"
        logical: str = "registries/aaosa.hocon"
        tree: bytes = json.dumps({"sha": "sha", "tree": [{"path": upstream, "type": "blob"}]}).encode("utf-8")
        responses: List[FakeHttpResponse] = [FakeHttpResponse(tree), FakeHttpResponse(b"{}"),
                                             FakeHttpResponse(tree), FakeHttpResponse(b"{ edited }")]
        with mock.patch.object(github_module.urllib.request, "urlopen", side_effect=responses) as urlopen:
            path: Optional[Path] = self.github.materialize(logical)
            self.assertIsNotNone(path)
            self.assertEqual(path.read_bytes(), b"{}")
            path.unlink()
            self.assertEqual(self.github.materialize(logical), path)
            self.assertEqual(path.read_bytes(), b"{}")
            self.assertEqual(urlopen.call_count, 2)

            later: DependencyWorkspace = DependencyWorkspaceFactory.github(self.REPO, "main",
                                                                           cache_dir=self.github_mirror)
            self.assertEqual(later.materialize(logical), path)
            self.assertEqual(path.read_bytes(), b"{ edited }")
            self.assertEqual(urlopen.call_count, 4)

    def test_github_a_later_build_reads_the_repository_again(self) -> None:
        """
        Tests that each build reads the repository, so a file edited upstream reaches
        the next build and replaces the mirrored copy.
        """
        with self.repository(["neuro_san_studio/registries/aaosa.hocon"]):
            self.github.materialize("registries/aaosa.hocon")
        # A workspace with no memory, as the next build process has.
        later: DependencyWorkspace = DependencyWorkspaceFactory.github(self.REPO, "main", cache_dir=self.github_mirror)
        with self.repository(["neuro_san_studio/registries/aaosa.hocon"], raw=b"{ edited }"):
            path: Optional[Path] = later.materialize("registries/aaosa.hocon")
        self.assertEqual(path.read_bytes(), b"{ edited }")

    def test_github_refs_with_slashes_get_separate_flat_mirrors(self) -> None:
        """
        Tests that a ref containing `/` does not put its mirror inside the mirror of a
        shorter ref, where that ref's includes could reach it, and that
        refs which read alike once sanitized still get separate mirrors.
        """
        home: Path = self.github_mirror.parent / "home"
        root: Path = (home / ".cache" / "nsdeploy").resolve()
        bases: List[Path] = []
        with mock.patch.object(Path, "home", return_value=home):
            # One workspace per ref, recording where each mirror is.
            for ref in ["release", "release/feature", "release_feature"]:  # type: str
                bases.append(DependencyWorkspaceFactory.github(self.REPO, ref).include_base())
        self.assertEqual(len(set(bases)), 3)
        # Every mirror is directly under the nsdeploy cache root, so none holds another.
        for base in bases:  # type: Path
            self.assertEqual(base.parent, root)

    def test_github_an_offline_build_uses_the_mirror(self) -> None:
        """
        Tests that a mirror filled by an earlier build still serves a build that cannot
        reach the repository, and that a file it lacks still fails.
        """
        mirrored: Path = self.github_mirror / "registries" / "aaosa.hocon"
        mirrored.parent.mkdir(parents=True)
        mirrored.write_text("{}", encoding="utf-8")
        with self.offline_repository():
            self.assertEqual(self.github.materialize("registries/aaosa.hocon"), mirrored)
            with self.assertRaises(OSError):
                self.github.materialize("registries/absent.hocon")
            self.assertIsNone(self.github.materialize("../escape.hocon"))

    def test_github_a_truncated_listing_falls_back_to_the_mirror_once(self) -> None:
        """
        Tests that a truncated response from GitHub takes the same path as an
        unreachable one: the mirrored copy is served, and the failed listing is not
        asked for again by a later include of the same build.
        """
        mirrored: Path = self.github_mirror / "registries" / "aaosa.hocon"
        mirrored.parent.mkdir(parents=True)
        mirrored.write_text("{}", encoding="utf-8")
        truncated: http.client.IncompleteRead = http.client.IncompleteRead(b"{", 10)
        urlopen: mock.MagicMock = mock.MagicMock(return_value=FakeHttpResponse(b""))
        with (mock.patch.object(github_module.urllib.request, "urlopen", urlopen),
              mock.patch.object(FakeHttpResponse, "read", side_effect=truncated)):
            self.assertEqual(self.github.materialize("registries/aaosa.hocon"), mirrored)
            self.assertEqual(self.github.materialize("registries/aaosa.hocon"), mirrored)
        self.assertEqual(urlopen.call_count, 1)

    def test_github_an_offline_build_uses_a_mirrored_file(self) -> None:
        """
        Tests that a file left in the mirror by an earlier build is served when the
        repository cannot be reached, and that a file never mirrored is an error.
        """
        registries: Path = self.github_mirror / "registries"
        registries.mkdir(parents=True)
        (registries / "basic.hocon").write_text("{}", encoding="utf-8")
        with self.offline_repository():
            self.assertEqual(self.github.materialize("registries/basic.hocon"), registries / "basic.hocon")
            with self.assertRaises(OSError):
                self.github.materialize("registries/absent.hocon")

    def test_github_an_offline_build_answers_an_include_that_was_missing_online(self) -> None:
        """
        Tests that a network built online with a missing include can be built again
        offline, with the same include still missing rather than an error.
        """
        with self.repository(["registries/aaosa.hocon"]):
            self.assertIsNone(self.github.materialize("registries/llm_config.hocon"))
        later: DependencyWorkspace = DependencyWorkspaceFactory.github(self.REPO, "main", cache_dir=self.github_mirror)
        with self.offline_repository():
            self.assertIsNone(later.materialize("registries/llm_config.hocon"))

    def test_github_a_deleted_branch_is_an_error_even_with_old_copies(self) -> None:
        """
        Tests that a 404 on the listing, which means the repository or ref is gone,
        stops the build instead of serving what an earlier build mirrored.
        """
        mirrored: Path = self.github_mirror / "registries" / "aaosa.hocon"
        mirrored.parent.mkdir(parents=True)
        mirrored.write_text("{}", encoding="utf-8")
        not_found: urllib.error.HTTPError = urllib.error.HTTPError(
            "https://api.github.com/", 404, "Not Found", Message(), None)
        with mock.patch.object(github_module.urllib.request, "urlopen", side_effect=not_found):
            with self.assertRaises(FileNotFoundError):
                self.github.materialize("registries/aaosa.hocon")

    def test_local_a_deleted_checkout_is_an_error_even_with_old_copies(self) -> None:
        """
        Tests that a build against a checkout that was deleted fails, instead of running
        on the copies an earlier build left in the mirror.
        """
        self.assertIsNotNone(self.local.materialize("registries/aaosa.hocon"))
        shutil.rmtree(self.checkout)
        # setUp's cleanup removes the checkout again, so give it a directory to remove.
        self.addCleanup(self.checkout.mkdir)
        later: DependencyWorkspace = DependencyWorkspaceFactory.local(self.checkout, cache_dir=self.local_mirror)
        with self.assertRaises(FileNotFoundError):
            later.materialize("registries/aaosa.hocon")

    def test_github_rejects_a_path_outside_the_mirror(self) -> None:
        """
        Tests that a `..` in a network's include cannot answer with a file outside the
        mirror.
        """
        outside: Path = self.github_mirror.parent / "escape.hocon"
        outside.write_text("{}", encoding="utf-8")
        self.addCleanup(outside.unlink)
        with self.repository(["escape.hocon"]):
            self.assertIsNone(self.github.materialize("../escape.hocon"))
