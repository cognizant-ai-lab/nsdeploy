import unittest
from typing import Any
from typing import Dict

from nsdeploy.actions.cors_probe import CorsProbe
from tests.actions.recording_fetcher import RecordingFetcher


class TestCorsProbe(unittest.TestCase):
    """
    Tests for the CORS preflight checks of discovered actions.
    """

    API_ACTION: Dict[str, Any] = {"request": {"kind": "http", "url": "https://api.test/orders/{id}",
                                              "method": "POST", "body": True}}

    def test_without_a_site_url_every_check_is_unverified(self) -> None:
        """
        Check that no request is sent when the publishing site is unknown.
        """
        fetcher: RecordingFetcher = RecordingFetcher("")
        result: Dict[str, Any] = CorsProbe.probe(self.API_ACTION, "", fetcher.fetch)
        self.assertEqual(result.get("checks")[0].get("status"), "unverified")
        self.assertEqual(fetcher.get_calls(), [])

    def test_a_same_origin_url_needs_no_preflight(self) -> None:
        """
        Check that a URL on the publishing origin is same-origin without a request.
        """
        fetcher: RecordingFetcher = RecordingFetcher("")
        result: Dict[str, Any] = CorsProbe.probe(self.API_ACTION, "https://api.test/site", fetcher.fetch)
        self.assertEqual(result.get("checks"), [{"url": "https://api.test/orders/{id}", "status": "same-origin"}])
        self.assertEqual(fetcher.get_calls(), [])

    def test_a_permitting_preflight_is_recorded(self) -> None:
        """
        Check that the template is filled and an answer that permits origin, method and header is accepted.
        """
        fetcher: RecordingFetcher = RecordingFetcher("", options_headers={
            "Access-Control-Allow-Origin": "https://agent.test", "Access-Control-Allow-Methods": "post",
            "Access-Control-Allow-Headers": "Content-Type"})
        result: Dict[str, Any] = CorsProbe.probe(self.API_ACTION, "https://agent.test", fetcher.fetch)
        self.assertEqual(result.get("checks")[0].get("status"), "preflight-permitted")
        self.assertEqual(fetcher.get_calls(), [("https://api.test/orders/nsdeploy-probe", "OPTIONS")])

    def test_a_preflight_without_the_header_permission_is_unverified(self) -> None:
        """
        Check that a JSON body needs the content-type header permission.
        """
        fetcher: RecordingFetcher = RecordingFetcher("", options_headers={
            "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "*"})
        result: Dict[str, Any] = CorsProbe.probe(self.API_ACTION, "https://agent.test", fetcher.fetch)
        self.assertEqual(result.get("checks")[0].get("status"), "unverified")
        self.assertEqual(result.get("checks")[0].get("httpStatus"), 200)


if __name__ == "__main__":
    unittest.main()
