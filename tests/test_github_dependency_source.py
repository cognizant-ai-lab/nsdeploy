import http.client
import json
import unittest
import urllib.error
import urllib.request
from typing import Dict
from typing import List
from typing import Optional
from unittest import mock

import nsdeploy.dependency_sources.github_dependency_source as github_module
from nsdeploy.dependency_sources.github_dependency_source import GithubDependencySource
from tests.fake_http_response import FakeHttpResponse

REPO = "cognizant-ai-lab/neuro-san-studio"
TREE_SHA = "c0ffee" + "0" * 34
TOKEN = "ghp_not_a_real_token"


# pylint: disable-next=too-many-public-methods  # one test per rule this source applies
class TestGithubDependencySource(unittest.TestCase):
    """A dependency source read from a GitHub repository.

    No test here reaches the network. `urlopen` is replaced, so what is pinned is the
    contract: which URL is asked for, which header goes with it, how a listing is
    turned into paths, and which failures are an absent file rather than a fault.
    """

    def setUp(self) -> None:
        """
        Answer from a prepared table of URLs, with the real request still built.

        `urlopen` is what is replaced, not the source's own `_get`: the headers these
        tests assert on are the ones the code actually put on the request, so a change
        to how a credential is attached is caught here rather than mirrored.
        """
        self.requests: List[urllib.request.Request] = []
        self.answers: Dict[str, bytes] = {}
        self.status: Dict[str, int] = {}
        patcher = mock.patch.object(github_module.urllib.request, "urlopen",
                                    side_effect=self._open)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.source: GithubDependencySource = GithubDependencySource(REPO, "main")

    # pylint: disable-next=unused-argument  # urlopen's signature, not this double's
    def _open(self, request: urllib.request.Request, timeout: float = 0.0) -> "FakeHttpResponse":
        """
        Stand in for one HTTP GET, recording the request the source built.

        :param request: The request the source assembled.
        :param timeout: Ignored; nothing here blocks.
        :return: A context manager over the prepared body.
        :raises urllib.error.HTTPError: For a URL the table gives a failing status.
        """
        self.requests.append(request)
        url: str = request.full_url
        code: int = self.status.get(url, 200)
        if code != 200:
            raise urllib.error.HTTPError(url, code, "prepared", None, None)
        return FakeHttpResponse(self.answers.get(url, b""))

    @property
    def requested(self) -> List[str]:
        """
        The URLs asked for, in order.

        :return: The URLs.
        """
        urls: List[str] = []
        # One entry per recorded request, so a test can assert on order.
        for request in self.requests:
            urls.append(request.full_url)
        return urls

    def header_for(self, url: str, name: str) -> Optional[str]:
        """
        The header the source put on its own request for a URL.

        :param url: The URL asked for.
        :param name: The header name.
        :return: The header value, or None when it was not sent.
        """
        # The last request for that URL is the one a test has just caused.
        for request in reversed(self.requests):
            if request.full_url == url:
                return request.get_header(name.capitalize())
        return None

    @staticmethod
    def _tree(paths: List[str], sha: str = TREE_SHA) -> bytes:
        """
        Render a git trees response.

        :param paths: The file paths it should list.
        :param sha: The tree sha to report.
        :return: The JSON body.
        """
        entries: List[Dict[str, str]] = []
        # GitHub's own names: a "blob" entry per file, a "tree" entry per directory.
        for path in paths:
            entries.append({"path": path, "type": "blob"})
        entries.append({"path": "registries", "type": "tree"})
        return json.dumps({"sha": sha, "tree": entries}).encode("utf-8")

    def _serve_tree(self, paths: List[str], sha: str = TREE_SHA) -> str:
        """
        Prepare the listing this source will ask for.

        :param paths: The file paths it should list.
        :param sha: The tree sha to report.
        :return: The listing URL.
        """
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.answers[url] = self._tree(paths, sha)
        return url

    def _raw_url(self, path: str) -> str:
        """
        The URL this source reads one file from.

        :param path: The file path.
        :return: The raw URL.
        """
        return GithubDependencySource.RAW_URL.format(repo=REPO, ref="main", path=path)

    # --- identity ----------------------------------------------------------
    def test_the_identity_names_the_repository_and_ref(self):
        """The identity names the repository and the ref."""
        self.assertEqual(self.source.identity(), f"github:{REPO}@main")

    def test_the_identity_carries_no_token(self):
        """It reaches build logs and the warnings a reader sees."""
        secret: str = "ghp_not_a_real_token"
        named: GithubDependencySource = GithubDependencySource(REPO, "main", token=secret)
        self.assertNotIn(secret, named.identity())

    # --- listing -----------------------------------------------------------
    def test_the_listing_keeps_files_and_drops_directories(self):
        """The listing keeps files and drops directories."""
        self._serve_tree(["registries/aaosa.hocon", "coded_tools/web_fetch.py"])
        self.assertEqual(self.source.list_paths(),
                         ["registries/aaosa.hocon", "coded_tools/web_fetch.py"])

    def test_the_listing_is_fetched_once_per_source(self):
        """It is the rate-limited call, so asking twice must not cost twice."""
        self._serve_tree(["registries/aaosa.hocon"])
        self.source.list_paths()
        self.source.list_paths()
        self.assertEqual(len(self.requested), 1)

    def test_the_listing_is_asked_for_with_one_recursive_request(self):
        """Walking the tree a directory at a time would cost a request per directory,
        which is the allowance this source has least of."""
        url: str = self._serve_tree(["registries/aaosa.hocon"])
        self.source.list_paths()
        self.assertEqual(self.requested, [url])
        self.assertIn("recursive=1", url)

    def test_a_repository_or_ref_that_is_not_there_is_an_error(self):
        """A 404 on the listing is a repository or ref that does not exist, which is a
        different thing from a source that lacks one file."""
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.status[url] = 404
        with self.assertRaises(FileNotFoundError) as caught:
            self.source.list_paths()
        self.assertIn(REPO, str(caught.exception))

    def test_being_rate_limited_is_raised_rather_than_read_as_an_empty_source(self):
        """Reporting no files would make a build report every include as missing and
        say nothing about the cause."""
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.status[url] = 403
        with self.assertRaises(urllib.error.HTTPError):
            self.source.list_paths()

    # --- revision ----------------------------------------------------------
    def test_the_revision_is_the_sha_of_the_tree_that_was_listed(self):
        """The revision is the sha of the tree that was listed."""
        self._serve_tree(["registries/aaosa.hocon"])
        self.assertEqual(self.source.revision(), TREE_SHA)

    def test_the_revision_does_not_depend_on_what_was_asked_first(self):
        """Asking for the revision before the listing loads it, so a caller's order of
        questions cannot change the answer — and both still cost one request."""
        self._serve_tree(["registries/aaosa.hocon"])
        self.assertEqual(self.source.revision(), TREE_SHA)
        self.assertEqual(self.source.list_paths(), ["registries/aaosa.hocon"])
        self.assertEqual(len(self.requested), 1)

    def test_a_listing_without_a_sha_reports_no_revision(self):
        """An empty revision is the contract's answer for "cannot tell"."""
        self._serve_tree(["registries/aaosa.hocon"], sha="")
        self.assertEqual(self.source.revision(), "")

    # --- reading -----------------------------------------------------------
    def test_a_file_is_read_from_the_raw_host(self):
        """Not from the API: raw.githubusercontent.com is not part of the hourly
        allowance, which is why reading files is cheap and listing them is not."""
        url: str = self._raw_url("registries/aaosa.hocon")
        self.answers[url] = b"{}"
        self.assertEqual(self.source.read("registries/aaosa.hocon"), b"{}")
        self.assertEqual(self.requested, [url])

    def test_successful_empty_files_are_downloaded_once(self) -> None:
        """An empty file is a successful response and is cached like any other file."""
        path: str = "registries/empty.hocon"
        url: str = self._raw_url(path)
        self.answers[url] = b""
        self.assertEqual(self.source.read(path), b"")
        self.assertEqual(self.source.read(path), b"")
        self.assertEqual(self.requested, [url])

    def test_downloads_are_cached_by_path(self) -> None:
        """Different files get independent cached contents."""
        first: str = "registries/aaosa.hocon"
        second: str = "registries/other.hocon"
        first_url: str = self._raw_url(first)
        second_url: str = self._raw_url(second)
        self.answers[first_url] = b"{a: 1}"
        self.answers[second_url] = b"{a: 2}"
        self.assertEqual(self.source.read(first), b"{a: 1}")
        self.assertEqual(self.source.read(second), b"{a: 2}")
        self.assertEqual(self.source.read(first), b"{a: 1}")
        self.assertEqual(self.source.read(second), b"{a: 2}")
        self.assertEqual(self.requested, [first_url, second_url])

    def test_missing_files_and_failed_downloads_are_retried(self) -> None:
        """A failed or missing download is not a successful answer to reuse."""
        path: str = "registries/aaosa.hocon"
        url: str = self._raw_url(path)
        self.status[url] = 404
        self.assertIsNone(self.source.read(path))
        self.status[url] = 403
        with self.assertRaises(urllib.error.HTTPError):
            self.source.read(path)
        self.status[url] = 200
        self.answers[url] = b"{}"
        self.assertEqual(self.source.read(path), b"{}")
        self.assertEqual(self.source.read(path), b"{}")
        self.assertEqual(self.requested, [url, url, url])

    def test_downloads_are_not_shared_between_credentials(self) -> None:
        """A successful authenticated read cannot satisfy an anonymous source's read."""
        path: str = "registries/aaosa.hocon"
        url: str = self._raw_url(path)
        named: GithubDependencySource = GithubDependencySource(REPO, "main", token=TOKEN)
        self.answers[url] = b"{}"
        self.assertEqual(named.read(path), b"{}")
        self.assertEqual(self.header_for(url, "Authorization"), f"Bearer {TOKEN}")
        self.status[url] = 404
        self.assertIsNone(self.source.read(path))
        self.assertIsNone(self.header_for(url, "Authorization"))
        self.assertEqual(self.requested, [url, url])

    def test_reading_a_file_does_not_need_the_listing(self):
        """A workspace that already knows the path should not pay for a listing."""
        url: str = self._raw_url("coded_tools/web_fetch.py")
        self.answers[url] = b"VALUE = 1\n"
        self.source.read("coded_tools/web_fetch.py")
        self.assertNotIn(GithubDependencySource.TREE_URL.format(repo=REPO, ref="main"), self.requested)

    def test_a_file_the_repository_does_not_have_reads_as_none(self):
        """A file the repository does not have reads as None."""
        url: str = self._raw_url("registries/absent.hocon")
        self.status[url] = 404
        self.assertIsNone(self.source.read("registries/absent.hocon"))

    def test_a_failure_other_than_absence_is_raised(self):
        """A failure other than absence is raised."""
        url: str = self._raw_url("registries/aaosa.hocon")
        self.status[url] = 500
        with self.assertRaises(urllib.error.HTTPError):
            self.source.read("registries/aaosa.hocon")

    def test_a_truncated_file_is_raised_as_an_os_error(self):
        """The source contract promises OSError for a fault, and a workspace falls back
        to its mirror only on OSError. http.client's IncompleteRead is not one."""
        truncated: http.client.IncompleteRead = http.client.IncompleteRead(b"{", 10)
        with mock.patch.object(FakeHttpResponse, "read", side_effect=truncated):
            with self.assertRaises(OSError) as raised:
                self.source.read("registries/aaosa.hocon")
        self.assertIsInstance(raised.exception.__cause__, http.client.IncompleteRead)

    def test_a_truncated_listing_is_raised_as_an_os_error(self):
        """A workspace remembers a failed listing only when it is an OSError."""
        truncated: http.client.IncompleteRead = http.client.IncompleteRead(b"{", 10)
        with mock.patch.object(FakeHttpResponse, "read", side_effect=truncated):
            with self.assertRaises(OSError):
                self.source.list_paths()

    def test_a_listing_that_is_not_json_is_raised_as_an_os_error(self):
        """A proxy can answer 200 with an HTML page. That is a fault, not an empty
        listing, and a workspace falls back to its mirror only on OSError."""
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.answers[url] = b"<html>sign in</html>"
        with self.assertRaises(OSError) as raised:
            self.source.list_paths()
        self.assertIsInstance(raised.exception.__cause__, ValueError)

    def test_a_listing_that_is_not_utf8_is_raised_as_an_os_error(self):
        """A body that cannot be decoded is the same fault as one that cannot be parsed."""
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.answers[url] = b"\xff\xfe"
        with self.assertRaises(OSError):
            self.source.list_paths()

    def test_a_listing_that_is_not_a_json_object_is_raised_as_an_os_error(self):
        """Valid JSON of the wrong shape is not a listing either."""
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.answers[url] = b'["registries/aaosa.hocon"]'
        with self.assertRaises(OSError):
            self.source.list_paths()

    def test_entries_that_are_not_objects_are_skipped(self):
        """One malformed entry does not make the rest of the listing unusable."""
        body: bytes = json.dumps({"sha": TREE_SHA, "tree": ["junk", {"path": "registries/aaosa.hocon",
                                                                     "type": "blob"}]}).encode("utf-8")
        url: str = GithubDependencySource.TREE_URL.format(repo=REPO, ref="main")
        self.answers[url] = body
        self.assertEqual(self.source.list_paths(), ["registries/aaosa.hocon"])

    def test_a_malformed_response_is_raised_as_an_os_error(self):
        """Every http.client protocol error is a fault, not only a truncated body."""
        malformed: http.client.BadStatusLine = http.client.BadStatusLine("garbage")
        with mock.patch.object(github_module.urllib.request, "urlopen", side_effect=malformed):
            with self.assertRaises(OSError):
                self.source.read("registries/aaosa.hocon")

    # --- URL encoding ------------------------------------------------------
    def test_a_name_a_url_gives_meaning_to_is_encoded_in_the_path(self):
        """`a#b.hocon` is a valid file name. Interpolated as text it ends the path and
        starts a fragment, so the request asks for `a` and GitHub answers 404."""
        self.source.read("registries/a#b.hocon")
        self.assertEqual(self.requested,
                         [f"https://raw.githubusercontent.com/{REPO}/main/registries/a%23b.hocon"])

    def test_a_space_in_a_path_is_encoded(self):
        """A space is not allowed in a request line at all."""
        self.source.read("registries/my network.hocon")
        self.assertEqual(self.requested,
                         [f"https://raw.githubusercontent.com/{REPO}/main/registries/my%20network.hocon"])

    def test_directory_separators_survive_encoding(self):
        """Encoding them would ask for one file whose name contains slashes."""
        self.source.read("neuro_san_studio/registries/aaosa.hocon")
        self.assertIn("/neuro_san_studio/registries/aaosa.hocon", self.requested[0])

    def test_a_ref_a_url_gives_meaning_to_is_encoded_on_both_endpoints(self):
        """`release#1` is a valid tag, and the file list is as unreachable without
        this as the files are."""
        named: GithubDependencySource = GithubDependencySource(REPO, "release#1")
        tree: str = f"https://api.github.com/repos/{REPO}/git/trees/release%231?recursive=1"
        self.answers[tree] = self._tree(["registries/aaosa.hocon"])
        named.list_paths()
        named.read("registries/aaosa.hocon")
        self.assertEqual(self.requested,
                         [tree,
                          f"https://raw.githubusercontent.com/{REPO}/release%231/registries/aaosa.hocon"])

    def test_a_ref_that_contains_a_separator_is_left_alone(self):
        """Both endpoints resolve a branch such as `feature/x` only when the separator
        arrives unencoded."""
        named: GithubDependencySource = GithubDependencySource(REPO, "feature/x")
        tree: str = f"https://api.github.com/repos/{REPO}/git/trees/feature/x?recursive=1"
        self.answers[tree] = self._tree(["registries/aaosa.hocon"])
        named.list_paths()
        self.assertEqual(self.requested, [tree])

    # --- credentials -------------------------------------------------------
    def test_no_token_is_sent_when_none_was_given(self):
        """A source is read in processes that run uploaded code, so a source helps
        itself to no credential: the token is a constructor argument."""
        url: str = self._serve_tree(["registries/aaosa.hocon"])
        self.source.list_paths()
        self.assertIsNone(self.header_for(url, "Authorization"))

    def test_a_token_is_sent_to_both_github_hosts(self):
        """A private source refuses the listing without it, and every file too."""
        named: GithubDependencySource = GithubDependencySource(REPO, "main", token=TOKEN)
        tree: str = self._serve_tree(["registries/aaosa.hocon"])
        raw: str = self._raw_url("registries/aaosa.hocon")
        self.answers[raw] = b"{}"
        named.list_paths()
        named.read("registries/aaosa.hocon")
        # Both hosts, so a private source can be listed and then read.
        for url in (tree, raw):
            with self.subTest(url=url):
                self.assertEqual(self.header_for(url, "Authorization"), f"Bearer {TOKEN}")

    def test_no_token_is_sent_anywhere_else(self):
        """A ref or a path cannot be made to point the credential at another host."""
        named: GithubDependencySource = GithubDependencySource(REPO, "main", token=TOKEN)
        elsewhere: str = "https://evil.example.com/registries/aaosa.hocon"
        self.answers[elsewhere] = b"{}"
        # Through the source's own fetch, so the rule under test is the one the code
        # applies rather than one restated here.
        named._get(elsewhere)  # pylint: disable=protected-access
        self.assertIsNone(self.header_for(elsewhere, "Authorization"))


if __name__ == "__main__":
    unittest.main()
