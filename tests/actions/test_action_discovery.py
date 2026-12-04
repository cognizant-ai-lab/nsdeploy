import json
import unittest
from typing import Any
from typing import Dict
from typing import List
from typing import Tuple

from nsdeploy.actions.action_discovery import ActionDiscovery
from tests.actions.discovery_samples import DiscoverySamples
from tests.actions.recording_fetcher import RecordingFetcher


class TestActionDiscovery(unittest.TestCase):
    """
    Tests for the bounded crawl that discovers forms and OpenAPI operations.
    """

    def test_crawl_is_bounded_and_never_submits(self) -> None:
        """
        Check that the page limit holds and only GET and OPTIONS requests are sent.
        """
        links: str = ('<a href="/docs/next">Docs</a><a href="/delete?id=1">Delete</a>'
                      '<a href="https://other.test/form">Other</a>')
        fetcher: RecordingFetcher = RecordingFetcher(
            DiscoverySamples.FORM + links,
            options_headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, GET"})
        doc: Dict[str, Any] = ActionDiscovery.discover("https://forms.test/form", site_url="https://agent.test",
                                                       max_pages=1, fetcher=fetcher.fetch)
        self.assertEqual(doc.get("visited"), ["https://forms.test/form"])
        self.assertEqual(fetcher.get_methods(), ["GET", "OPTIONS", "OPTIONS"])
        self.assertEqual(doc.get("actions")[0].get("cors").get("checks")[0].get("status"), "preflight-permitted")

    def test_missing_cors_stays_unverified(self) -> None:
        """
        Check that a preflight answer without CORS headers leaves the action unverified.
        """
        fetcher: RecordingFetcher = RecordingFetcher(DiscoverySamples.FORM)
        doc: Dict[str, Any] = ActionDiscovery.discover("https://forms.test/form", site_url="https://agent.test",
                                                       fetcher=fetcher.fetch)
        self.assertEqual(doc.get("actions")[0].get("cors").get("checks")[0].get("status"), "unverified")

    def test_linked_spec_discovery_ignores_mail_and_foreign_links(self) -> None:
        """
        Check that a same-origin OpenAPI link is read and mail and other-origin links are not.
        """
        links: str = ('<a href="mailto:test@example.com">Email</a><a href="/openapi.json">API</a>'
                      '<a href="https://other.test/spec.json">Other</a>')
        fetcher: RecordingFetcher = RecordingFetcher(
            links, bodies={"https://docs.test/openapi.json": json.dumps(DiscoverySamples.spec())}, options_status=403)
        doc: Dict[str, Any] = ActionDiscovery.discover("https://docs.test/", fetcher=fetcher.fetch)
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
        doc: Dict[str, Any] = ActionDiscovery.discover("https://forms.test/", fetcher=fetcher.fetch)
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
                ActionDiscovery.discover("https://forms.test/", max_pages=limit, fetcher=fetcher.fetch)


if __name__ == "__main__":
    unittest.main()
