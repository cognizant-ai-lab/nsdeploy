import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from typing_extensions import override

from nsdeploy.interfaces.dependency_source import DependencySource


class GithubDependencySource(DependencySource):
    """A dependency source read from a GitHub repository at one ref.

    Two endpoints, each doing one job. The listing comes from the git trees API,
    which costs one request and is rate limited; a file comes from
    raw.githubusercontent.com, which is not part of that allowance. Keeping them
    distinct is why `list_paths` is the expensive call and `read` is not.

    The listing and successful file downloads are memoized for this object's own
    lifetime. Each build creates its own source, so the next build reads fresh files.
    No cache is shared between builds or credentials.

    **No credential is read from the environment, on purpose.** The token is a
    constructor argument so that whoever holds it decides who gets one. A source is
    also read inside processes that run uploaded code, and a source that helped
    itself to `GITHUB_TOKEN` would hand that credential to every one of them.
    """

    TREE_URL: str = "https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"
    RAW_URL: str = "https://raw.githubusercontent.com/{repo}/{ref}/{path}"
    # Both are GitHub, and a private repository needs the token on each: the listing is
    # refused without it, and so is every file.
    AUTHENTICATED_HOSTS: tuple = ("https://api.github.com/", "https://raw.githubusercontent.com/")
    TIMEOUT_SECONDS: float = 30.0

    def __init__(self, repo: str, ref: str = "main", token: str = "") -> None:
        """
        Read the dependencies published by `repo` at `ref`.

        :param repo: The repository, as `owner/name`.
        :param ref: The branch, tag or commit to read.
        :param token: A GitHub token, or an empty string to read anonymously.
        """
        self._repo: str = repo
        self._ref: str = ref
        self._token: str = token
        self._paths: Optional[List[str]] = None
        self._revision: str = ""
        self._files: Dict[str, bytes] = {}

    @override
    def identity(self) -> str:
        """
        Name this repository and ref for build output.

        The token is deliberately absent: this string reaches build logs and the
        warnings a reader sees.

        :return: The repository and ref.
        """
        return f"github:{self._repo}@{self._ref}"

    @override
    def revision(self) -> str:
        """
        Report the sha of the tree this listing came from.

        Reading it loads the listing if that has not happened yet, so the answer does
        not depend on the order a caller asks its questions. Both answers come from
        one request either way.

        :return: The tree sha, or an empty string when GitHub did not report one.
        :raises FileNotFoundError: If the repository or ref cannot be read.
        :raises OSError: If the listing cannot be fetched.
        """
        self._load()
        return self._revision

    @override
    def list_paths(self) -> List[str]:
        """
        Every file in the repository at this ref.

        :return: The file paths, relative to the repository root.
        :raises FileNotFoundError: If the repository or ref cannot be read.
        :raises OSError: If the listing cannot be fetched.
        """
        self._load()
        # _load leaves this set; the check is for the type checker, not for a case
        # that can happen.
        return self._paths if self._paths is not None else []

    @override
    def read(self, path: str) -> Optional[bytes]:
        """
        Download one file of the repository, reusing successful reads in this source.

        :param path: A path exactly as `list_paths` returned it.
        :return: The file's bytes, or None when the repository has no such file.
        :raises OSError: If the file exists but cannot be fetched.
        """
        cached: Optional[bytes] = self._files.get(path)
        if cached is not None:
            return cached
        repo: str = GithubDependencySource._quote(self._repo)
        ref: str = GithubDependencySource._quote(self._ref)
        wanted: str = GithubDependencySource._quote(path)
        url: str = GithubDependencySource.RAW_URL.format(repo=repo, ref=ref, path=wanted)
        body: Optional[bytes] = self._get(url)
        # A missing file or failed request is not a successful download.
        if body is not None:
            self._files[path] = body
        return body

    def _load(self) -> None:
        """
        Fetch the listing and the tree sha, once per instance.

        :raises FileNotFoundError: If the repository or ref cannot be read.
        :raises OSError: If the listing cannot be fetched or is not a usable listing.
        """
        if self._paths is not None:
            return
        repo: str = GithubDependencySource._quote(self._repo)
        ref: str = GithubDependencySource._quote(self._ref)
        url: str = GithubDependencySource.TREE_URL.format(repo=repo, ref=ref)
        body: Optional[bytes] = self._get(url)
        if body is None:
            # A 404 on the listing is a repository or ref that does not exist, which
            # is a different thing from a repository that lacks one file.
            raise FileNotFoundError(f"cannot read the file list for {self.identity()}")
        tree: Dict[str, Any] = self._parse_listing(url, body)
        if tree.get("truncated"):
            raise OSError(f"incomplete file list for {self.identity()}: GitHub truncated the tree")
        found: List[str] = []
        # "tree" and "blob" are GitHub's own names for a directory entry and a file
        # entry; a source's content is the files.
        for entry in tree.get("tree", []):
            if isinstance(entry, dict) and entry.get("type") == "blob":
                found.append(str(entry.get("path")))
        self._revision = str(tree.get("sha") or "")
        self._paths = found

    @staticmethod
    def _parse_listing(url: str, body: bytes) -> Dict[str, Any]:
        """
        Parse the body of a tree listing.

        A body that is not a JSON object is a fault, not an empty listing: a proxy that
        answers 200 with an HTML page, for example. It is raised as OSError, as the
        source contract promises, so that a workspace falls back to its mirror and
        remembers the failed listing.

        :param url: The URL the body came from, for the error message.
        :param body: The response body.
        :return: The parsed listing.
        :raises OSError: If the body is not UTF-8 JSON or not a JSON object.
        """
        parsed: Any = None
        try:
            parsed = json.loads(body.decode("utf-8"))
        except ValueError as exception:
            # UnicodeDecodeError and json.JSONDecodeError are both ValueError.
            raise OSError(f"the file list from {url} is not JSON: {exception}") from exception
        if not isinstance(parsed, dict):
            raise OSError(f"the file list from {url} is not a JSON object")
        return parsed

    @staticmethod
    def _quote(value: str) -> str:
        """
        Percent-encode one part of a URL.

        A repository holds names that a URL gives its own meaning to. `a#b.hocon` is a
        valid file name, and interpolated as text it ends the path and starts a
        fragment, so the request asks for `a` and GitHub answers 404; a space is not
        allowed in a request line at all. The ref has the same problem: `release#1` is
        a valid tag.

        `/` is deliberately left alone. It separates the directories of a path, and
        both endpoints resolve a ref that contains one, such as `feature/x`, only when
        it arrives unencoded.

        :param value: The repository, ref or path to put in a URL.
        :return: The encoded value.
        """
        return urllib.parse.quote(value, safe="/")

    def _get(self, url: str) -> Optional[bytes]:
        """
        Fetch one URL, treating a missing resource as an answer rather than a fault.

        :param url: The URL to fetch.
        :return: The response body, or None when GitHub reports it is not there.
        :raises OSError: If the request fails for any other reason, including a response
                         that is truncated or malformed.
        """
        headers: Dict[str, str] = {"User-Agent": "nsdeploy", "Accept": "*/*"}
        request: urllib.request.Request = urllib.request.Request(url, headers=headers)
        if self._token and url.startswith(GithubDependencySource.AUTHENTICATED_HOSTS):
            request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        try:
            with urllib.request.urlopen(request, timeout=GithubDependencySource.TIMEOUT_SECONDS) as response:
                return response.read()
        except urllib.error.HTTPError as exception:
            if exception.code == 404:
                return None
            # Everything else — rate limited, unauthorized, server error — is a fault
            # the caller has to see, not an absent file.
            raise
        except http.client.HTTPException as exception:
            # A truncated or malformed response, such as IncompleteRead, is not an
            # OSError. The source contract promises OSError for every fault, which is
            # what a workspace catches to fall back to the mirror and to remember a
            # failed listing.
            raise OSError(f"incomplete or malformed response from {url}: {exception!r}") from exception
