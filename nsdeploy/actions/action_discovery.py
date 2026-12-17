import json
import re
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import ValuesView
from urllib.parse import SplitResult
from urllib.parse import urljoin
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

from nsdeploy.actions.action_lock import ActionLock
from nsdeploy.actions.cors_probe import CorsProbe
from nsdeploy.actions.discovery_fetcher import DiscoveryFetcher
from nsdeploy.actions.fetcher import Fetcher
from nsdeploy.actions.form_action_builder import FormActionBuilder
from nsdeploy.actions.open_api_action_builder import OpenApiActionBuilder
from nsdeploy.actions.page import Page
from nsdeploy.actions.public_url import PublicUrl


class ActionDiscovery:
    """
    Bounded, read-only discovery of public forms and JSON OpenAPI 3 operations reachable from a site.

    Discovery reads the start page and follows only same-origin links that look like forms or API
    documentation, up to a page limit. It never runs page JavaScript, never submits a form and
    never follows a query link. Every action it finds is disabled; the publisher enables actions
    by reviewing the lock document.

    Discovery works with an `ActionLock`: the lock gives the start URL and specification, and
    `discover()` reuses the lock's actions unless a refresh is asked for. One instance holds the
    state of one discovery run, so call `discover()` once per instance.
    """

    MAX_PAGES_LIMIT: int = 20
    MAX_ACTIONS: int = 100
    DOCUMENTATION_LINK_RE: re.Pattern[str] = re.compile(r"(?:form|docs?|openapi|swagger|spec)(?:[./_-]|$)", re.I)
    DESTRUCTIVE_LINK_RE: re.Pattern[str] = re.compile(r"logout|delete|remove|checkout", re.I)
    SCRIPT_NOTE: str = ("Page JavaScript was not executed. JS-only actions require a documented API "
                        "or site-owned adapter.")

    def __init__(self, lock: ActionLock, site_url: str = "", max_pages: int = 6,
                 fetcher: Optional[Fetcher] = None) -> None:
        """
        Prepare a discovery run.

        :param lock: The lock that gives the sources and keeps the reviewed actions.
        :param site_url: The publishing site URL used for CORS probes, or an empty string when unknown.
        :param max_pages: The maximum number of pages to visit (1-20).
        :param fetcher: The fetcher that reads each URL, or None to read the network with `DiscoveryFetcher`.
        :raises ValueError: If the site URL is not a public HTTP(S) URL.
        """
        self._lock: ActionLock = lock
        self._max_pages: int = max_pages
        self._fetcher: Fetcher = fetcher if fetcher is not None else DiscoveryFetcher()
        self._cors_probe: CorsProbe = CorsProbe(site_url, self._fetcher)
        self._actions: List[Dict[str, Any]] = []
        self._issues: List[Dict[str, Any]] = []
        self._visited: List[str] = []

    def discover(self, refresh: bool = False, include_all: bool = False, allow: Sequence[str] = ()) -> Dict[str, Any]:
        """
        Reuse or (re)discover the lock's actions, apply the enablement choices and write the lock.

        :param refresh: Whether to rediscover even if the lock file exists.
        :param include_all: Whether to enable every discovered action.
        :param allow: Names of actions to enable.
        :return: The lock document.
        :raises ValueError: On an invalid lock, changed source, missing start URL, unknown names, or no
            enabled actions.
        :raises OSError: If the lock file cannot be read or written.
        """
        discovered: Dict[str, Any] = {}
        # Reuse an existing lock unless the publisher asked to rediscover.
        if self._lock.exists() and not refresh:
            self._lock.load()
        else:
            discovered = self.discover_without_action_lock()
            self._lock.record(discovered)
        doc: Dict[str, Any] = self._lock.review(include_all, allow)
        # A lock without a publishing site records its origin as None.
        site_origin: Optional[str] = self._cors_probe.get_site_origin() or None
        if doc.get("siteOrigin") != site_origin:
            print("   WARNING: publishing origin differs from the discovery checks; browser CORS needs verification.")
        return doc

    def discover_without_action_lock(self) -> Dict[str, Any]:
        """
        Discover native forms and OpenAPI operations from the lock's sources, without touching the lock file.

        :return: The discovery lock document.
        :raises ValueError: On a missing or invalid start URL, an out-of-range page limit, an unreadable
            specification or more than 100 operations.
        """
        start_url: Optional[str] = self._lock.get_site()
        if not start_url:
            raise ValueError("--action-site is required for initial discovery or refresh.")
        PublicUrl.check(start_url)
        if not 1 <= self._max_pages <= ActionDiscovery.MAX_PAGES_LIMIT:
            raise ValueError("--action-max-pages must be between 1 and 20.")
        spec_path: Optional[str] = self._lock.get_spec()
        if spec_path:
            self._read_spec(spec_path)
        self._crawl(start_url)
        actions: List[Dict[str, Any]] = ActionDiscovery._unique_by_name(self._actions)
        if len(actions) > ActionDiscovery.MAX_ACTIONS:
            raise ValueError("Discovery found more than 100 operations; narrow the source specification.")
        action: Dict[str, Any]
        # Record for each action whether the publishing site may call it.
        for action in actions:
            action["cors"] = self._cors_probe.probe(action)
        return {
            "version": 1,
            "source": start_url,
            "spec": str(spec_path) if spec_path else None,
            "siteOrigin": self._cors_probe.get_site_origin() or None,
            "visited": self._visited,
            "actions": actions,
            "issues": self._issues,
        }

    def _read_spec(self, spec_path: str) -> None:
        """
        Read an OpenAPI specification from a URL or a local file and add its operations.

        :param spec_path: The OpenAPI JSON path or URL.
        :raises ValueError: If the specification is not JSON or not OpenAPI 3.
        :raises OSError: If the local file cannot be read.
        """
        raw: str = ""
        source: str = str(spec_path)
        is_url: bool = source.startswith(("https://", "http://"))
        response: Dict[str, Any] = {}
        spec_file: Path
        if is_url:
            response = self._fetcher.fetch(spec_path)
            raw = response.get("body")
        else:
            spec_file = Path(spec_path)
            raw = spec_file.read_text(encoding="utf-8")
        spec: Dict[str, Any] = json.loads(raw)
        operations: List[Dict[str, Any]] = OpenApiActionBuilder.build_all(spec, source, self._issues)
        self._actions.extend(operations)

    def _crawl(self, start_url: str) -> None:
        """
        Visit pages breadth-first from the start URL until the queue is empty or the page limit is reached.

        :param start_url: The first page to visit.
        """
        # The queue lives only for one crawl, so it is local rather than instance state.
        queue: List[str] = [start_url]
        # A page that fails adds an issue and does not stop the crawl.
        # Stop when no page is waiting or the page limit is reached.
        while queue and len(self._visited) < self._max_pages:
            url: str = queue.pop(0)
            if url in self._visited:
                continue
            self._visited.append(url)
            try:
                self._visit(url, queue)
            except (ValueError, OSError) as exc:
                self._issues.append({"source": url, "reason": str(exc)})

    # pylint: disable-next=too-many-locals  # one linear page read
    def _visit(self, url: str, queue: List[str]) -> None:
        """
        Read one page and add its actions, issues and documentation links.

        :param url: The page URL.
        :param queue: The crawl queue that receives the page's documentation links.
        :raises ValueError: If the page cannot be read, or is JSON that is not an OpenAPI 3 specification.
        :raises OSError: If the connection fails.
        """
        response: Dict[str, Any] = self._fetcher.fetch(url)
        raw: str = response.get("body")
        stripped: str = raw.lstrip()
        operations: List[Dict[str, Any]] = []
        # A JSON answer is taken to be an OpenAPI specification.
        if stripped.startswith("{"):
            spec: Dict[str, Any] = json.loads(raw)
            operations = OpenApiActionBuilder.build_all(spec, url, self._issues)
            self._actions.extend(operations)
            return
        page: Page = Page(raw)
        forms: List[Dict[str, Any]] = page.get_forms()
        index: int
        form: Dict[str, Any]
        builder: FormActionBuilder
        built: Dict[str, Any]
        # Each form that cannot be converted adds an issue that says why.
        for index, form in enumerate(forms):
            try:
                builder = FormActionBuilder(url, form, index)
                built = builder.build()
                self._actions.append(built)
            except (ValueError, KeyError) as exc:
                self._issues.append({
                    "source": url,
                    "form": index + 1,
                    "reason": str(exc),
                })
        if page.get_script_count():
            self._issues.append({"source": url, "reason": self.SCRIPT_NOTE})
        href: str
        # Queue the links that lead to more forms or API documentation.
        for href in page.get_links():
            self._follow(url, href, queue)

    def _follow(self, url: str, href: str, queue: List[str]) -> None:
        """
        Queue a link if it is explicit documentation or form navigation on the start origin.

        Discovery never crawls query links, guessed endpoints or logout links, and never submits a
        form to explore the site.

        :param url: The URL of the page that holds the link.
        :param href: The link target, as written in the page.
        :param queue: The crawl queue that receives the link target.
        :raises ValueError: If the link target is not a public HTTP(S) URL.
        """
        joined: str = urljoin(url, href)
        parts: SplitResult = urlsplit(joined)
        # Skip a link that is not HTTP(S) or that carries credentials.
        if parts.scheme not in ("http", "https") or parts.username or parts.password:
            return
        # Drop the query and fragment of the link target.
        target: str = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        if "?" in href:
            return
        target_origin: str = PublicUrl.origin(target)
        site: Optional[str] = self._lock.get_site()
        site_origin: str = PublicUrl.origin(site)
        if target_origin != site_origin:
            return
        target_parts: SplitResult = urlsplit(target)
        if not self.DOCUMENTATION_LINK_RE.search(target_parts.path):
            return
        if self.DESTRUCTIVE_LINK_RE.search(target):
            return
        # Queue each page once, whether it is already visited or still waiting.
        if target not in self._visited and target not in queue:
            queue.append(target)

    @staticmethod
    def _unique_by_name(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Merge actions that have the same name.

        The same operation reached from several documentation links is one capability. The merged
        list keeps the position of the first action of each name and the content of the last.

        :param actions: The discovered actions.
        :return: One action per name.
        """
        by_name: Dict[str, Dict[str, Any]] = {}
        action: Dict[str, Any]
        # A later action with the same name replaces the earlier one in place.
        for action in actions:
            by_name[action.get("name")] = action
        merged: ValuesView[Dict[str, Any]] = by_name.values()
        unique: List[Dict[str, Any]] = list(merged)
        return unique
