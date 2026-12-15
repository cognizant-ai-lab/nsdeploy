import json
import re
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from urllib.parse import SplitResult
from urllib.parse import urljoin
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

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
    by reviewing the lock document (see `ActionLock`).

    One instance holds the state of one discovery run.
    """

    MAX_PAGES_LIMIT: int = 20
    MAX_ACTIONS: int = 100
    DOCUMENTATION_LINK_RE: re.Pattern[str] = re.compile(r"(?:form|docs?|openapi|swagger|spec)(?:[./_-]|$)", re.I)
    DESTRUCTIVE_LINK_RE: re.Pattern[str] = re.compile(r"logout|delete|remove|checkout", re.I)
    SCRIPT_NOTE: str = ("Page JavaScript was not executed. JS-only actions require a documented API "
                        "or site-owned adapter.")

    def __init__(self, start_url: str, fetcher: Fetcher) -> None:
        """
        Prepare a discovery run.

        :param start_url: The public start URL.
        :param fetcher: The fetcher that reads each URL.
        """
        self._start_url: str = start_url
        self._fetcher: Fetcher = fetcher
        self._actions: List[Dict[str, Any]] = []
        self._issues: List[Dict[str, Any]] = []
        self._visited: List[str] = []
        self._queue: List[str] = [start_url]

    @staticmethod
    def discover(start_url: str, spec_path: Optional[str] = None, site_url: str = "", max_pages: int = 6,
                 fetcher: Optional[Fetcher] = None) -> Dict[str, Any]:
        """
        Discover native forms and OpenAPI operations reachable from a site.

        :param start_url: The public start URL.
        :param spec_path: Optional OpenAPI JSON path or URL.
        :param site_url: The publishing site URL used for CORS probes.
        :param max_pages: The maximum number of pages to visit (1-20).
        :param fetcher: The fetcher, or None to read the network with `DiscoveryFetcher`.
        :return: The discovery lock document.
        :raises ValueError: On invalid arguments or more than 100 operations.
        """
        PublicUrl.check(start_url)
        if not 1 <= max_pages <= ActionDiscovery.MAX_PAGES_LIMIT:
            raise ValueError("--action-max-pages must be between 1 and 20.")
        run: ActionDiscovery = ActionDiscovery(start_url, fetcher if fetcher is not None else DiscoveryFetcher())
        return run.run(spec_path, site_url, max_pages)

    def run(self, spec_path: Optional[str], site_url: str, max_pages: int) -> Dict[str, Any]:
        """
        Run this discovery: read the specification, crawl, merge duplicates and probe CORS.

        :param spec_path: Optional OpenAPI JSON path or URL.
        :param site_url: The publishing site URL used for CORS probes.
        :param max_pages: The maximum number of pages to visit.
        :return: The discovery lock document.
        :raises ValueError: On an unreadable specification or more than 100 operations.
        """
        if spec_path:
            self._read_spec(spec_path)
        self._crawl(max_pages)
        actions: List[Dict[str, Any]] = ActionDiscovery._unique_by_name(self._actions)
        if len(actions) > ActionDiscovery.MAX_ACTIONS:
            raise ValueError("Discovery found more than 100 operations; narrow the source specification.")
        cors_probe: CorsProbe = CorsProbe(site_url, self._fetcher)
        action: Dict[str, Any]
        # Record for each action whether the publishing site may call it.
        for action in actions:
            action["cors"] = cors_probe.probe(action)
        site_origin: Optional[str] = PublicUrl.origin(site_url) if site_url else None
        return {
            "version": 1,
            "source": self._start_url,
            "spec": str(spec_path) if spec_path else None,
            "siteOrigin": site_origin,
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
        if str(spec_path).startswith(("https://", "http://")):
            raw = self._fetcher.fetch(spec_path).get("body")
        else:
            raw = Path(spec_path).read_text(encoding="utf-8")
        spec: Dict[str, Any] = json.loads(raw)
        self._actions.extend(OpenApiActionBuilder.build_all(spec, str(spec_path), self._issues))

    def _crawl(self, max_pages: int) -> None:
        """
        Visit pages breadth-first from the start URL until the queue is empty or the page limit is reached.

        :param max_pages: The maximum number of pages to visit.
        """
        # A page that fails adds an issue and does not stop the crawl.
        # Stop when no page is waiting or the page limit is reached.
        while self._queue and len(self._visited) < max_pages:
            url: str = self._queue.pop(0)
            if url in self._visited:
                continue
            self._visited.append(url)
            try:
                self._visit(url)
            except (ValueError, OSError) as exc:
                self._issues.append({"source": url, "reason": str(exc)})

    def _visit(self, url: str) -> None:
        """
        Read one page and add its actions, issues and documentation links.

        :param url: The page URL.
        :raises ValueError: If the page cannot be read, or is JSON that is not an OpenAPI 3 specification.
        :raises OSError: If the connection fails.
        """
        raw: str = self._fetcher.fetch(url).get("body")
        # A JSON answer is taken to be an OpenAPI specification.
        if raw.lstrip().startswith("{"):
            spec: Dict[str, Any] = json.loads(raw)
            self._actions.extend(OpenApiActionBuilder.build_all(spec, url, self._issues))
            return
        page: Page = Page(raw)
        index: int
        form: Dict[str, Any]
        # Each form that cannot be converted adds an issue that says why.
        for index, form in enumerate(page.get_forms()):
            try:
                self._actions.append(FormActionBuilder(url, form, index).build())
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
            self._follow(url, href)

    def _follow(self, url: str, href: str) -> None:
        """
        Queue a link if it is explicit documentation or form navigation on the start origin.

        Discovery never crawls query links, guessed endpoints or logout links, and never submits a
        form to explore the site.

        :param url: The URL of the page that holds the link.
        :param href: The link target, as written in the page.
        :raises ValueError: If the link target is not a public HTTP(S) URL.
        """
        parts: SplitResult = urlsplit(urljoin(url, href))
        # Skip a link that is not HTTP(S) or that carries credentials.
        if parts.scheme not in ("http", "https") or parts.username or parts.password:
            return
        # Drop the query and fragment of the link target.
        target: str = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        if "?" in href:
            return
        if PublicUrl.origin(target) != PublicUrl.origin(self._start_url):
            return
        if not self.DOCUMENTATION_LINK_RE.search(urlsplit(target).path):
            return
        if self.DESTRUCTIVE_LINK_RE.search(target):
            return
        # Queue each page once, whether it is already visited or still waiting.
        if target not in self._visited and target not in self._queue:
            self._queue.append(target)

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
        return list(by_name.values())
