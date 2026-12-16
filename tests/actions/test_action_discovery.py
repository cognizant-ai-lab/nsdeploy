import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Tuple

from nsdeploy.actions.action_discovery import ActionDiscovery
from nsdeploy.actions.action_lock import ActionLock
from tests.actions.discovery_samples import DiscoverySamples
from tests.actions.recording_fetcher import RecordingFetcher


class TestActionDiscovery(unittest.TestCase):
    """
    Tests for the bounded crawl that discovers forms and OpenAPI operations, and its use of the lock.
    """

    # discover_without_action_lock() never reads or writes the lock file, so the crawl tests need no real path.
    UNUSED_LOCK: str = "discovered-actions.json"

    @staticmethod
    def _discover(site: str, fetcher: RecordingFetcher, site_url: str = "", max_pages: int = 6) -> Dict[str, Any]:
        """
        Run discovery from a start URL without a lock file.

        :param site: The public start URL.
        :param fetcher: The fetcher that answers each request.
        :param site_url: The publishing site URL used for CORS probes.
        :param max_pages: The maximum number of pages to visit.
        :return: The discovery lock document.
        """
        lock: ActionLock = ActionLock(TestActionDiscovery.UNUSED_LOCK, site)
        return ActionDiscovery(lock, site_url, max_pages, fetcher).discover_without_action_lock()

    def test_crawl_is_bounded_and_never_submits(self) -> None:
        """
        Check that the page limit holds and only GET and OPTIONS requests are sent.
        """
        links: str = ('<a href="/docs/next">Docs</a><a href="/delete?id=1">Delete</a>'
                      '<a href="https://other.test/form">Other</a>')
        fetcher: RecordingFetcher = RecordingFetcher(
            DiscoverySamples.FORM + links,
            options_headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, GET"})
        doc: Dict[str, Any] = self._discover("https://forms.test/form", fetcher, "https://agent.test", 1)
        self.assertEqual(doc.get("visited"), ["https://forms.test/form"])
        self.assertEqual(fetcher.get_methods(), ["GET", "OPTIONS", "OPTIONS"])
        self.assertEqual(doc.get("actions")[0].get("cors").get("checks")[0].get("status"), "preflight-permitted")

    def test_missing_cors_stays_unverified(self) -> None:
        """
        Check that a preflight answer without CORS headers leaves the action unverified.
        """
        fetcher: RecordingFetcher = RecordingFetcher(DiscoverySamples.FORM)
        doc: Dict[str, Any] = self._discover("https://forms.test/form", fetcher, "https://agent.test")
        self.assertEqual(doc.get("actions")[0].get("cors").get("checks")[0].get("status"), "unverified")

    def test_linked_spec_discovery_ignores_mail_and_foreign_links(self) -> None:
        """
        Check that a same-origin OpenAPI link is read and mail and other-origin links are not.
        """
        links: str = ('<a href="mailto:test@example.com">Email</a><a href="/openapi.json">API</a>'
                      '<a href="https://other.test/spec.json">Other</a>')
        fetcher: RecordingFetcher = RecordingFetcher(
            links, bodies={"https://docs.test/openapi.json": json.dumps(DiscoverySamples.spec())}, options_status=403)
        doc: Dict[str, Any] = self._discover("https://docs.test/", fetcher)
        self.assertEqual(len(doc.get("actions")), 3)
        reads: List[str] = []
        call: Tuple[str, str]
        # Keep the URLs that were read with GET.
        for call in fetcher.get_calls():
            if call[1] == "GET":
                reads.append(call[0])
        self.assertEqual(reads, ["https://docs.test/", "https://docs.test/openapi.json"])

    def test_page_scripts_and_refused_forms_become_issues(self) -> None:
        """
        Check that a page with a script and a form with a password field each add an issue.
        """
        html: str = '<script>x()</script><form action="/login" method="post"><input type="password" name="pw"></form>'
        fetcher: RecordingFetcher = RecordingFetcher(html)
        doc: Dict[str, Any] = self._discover("https://forms.test/", fetcher)
        self.assertEqual(doc.get("actions"), [])
        reasons: List[str] = []
        issue: Dict[str, Any]
        # Collect the reason of each issue.
        for issue in doc.get("issues"):
            reasons.append(issue.get("reason"))
        self.assertEqual(len(reasons), 2)
        self.assertIn("credentials", reasons[0])
        self.assertIn("JavaScript was not executed", reasons[1])

    def test_the_page_limit_must_be_in_range(self) -> None:
        """
        Check that a page limit of 0 or more than 20 raises ValueError.
        """
        fetcher: RecordingFetcher = RecordingFetcher("")
        limit: int
        # Each limit is just outside the permitted range.
        for limit in (0, 21):
            with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                self._discover("https://forms.test/", fetcher, max_pages=limit)

    def test_discover_reuses_the_lock_until_a_refresh(self) -> None:
        """
        Check that discover crawls once, reuses the written lock, and crawls again on refresh.
        """
        fetcher: RecordingFetcher = RecordingFetcher(DiscoverySamples.FORM)
        directory: str
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            path: Path = Path(directory) / "discovered-actions.json"
            site: str = "https://forms.test/form"
            first: Dict[str, Any] = ActionDiscovery(ActionLock(path, site), fetcher=fetcher).discover(include_all=True)
            self.assertTrue(path.exists())
            reads: int = len(fetcher.get_calls())
            reused: Dict[str, Any] = ActionDiscovery(ActionLock(path), fetcher=fetcher).discover()
            self.assertEqual(reused.get("actions"), first.get("actions"))
            self.assertEqual(len(fetcher.get_calls()), reads)
            ActionDiscovery(ActionLock(path, site), fetcher=fetcher).discover(refresh=True, include_all=True)
            self.assertGreater(len(fetcher.get_calls()), reads)

    def test_initial_discovery_needs_a_site(self) -> None:
        """
        Check that a missing lock without a start URL raises ValueError.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            lock: ActionLock = ActionLock(Path(directory) / "discovered-actions.json")
            with self.assertRaisesRegex(ValueError, "--action-site is required"):
                ActionDiscovery(lock, fetcher=RecordingFetcher("")).discover()


if __name__ == "__main__":
    unittest.main()
