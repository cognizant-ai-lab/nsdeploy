import unittest

from nsdeploy.actions.discovery_fetcher import DiscoveryFetcher
from nsdeploy.actions.fetcher import Fetcher
from tests.actions.recording_fetcher import RecordingFetcher


class TestFetcher(unittest.TestCase):
    """
    Tests for the `Fetcher` interface.
    """

    def test_interface_fetch_is_not_implemented(self) -> None:
        """
        Check that the interface's own `fetch` refuses to run, so an implementation must override it.
        """
        with self.assertRaises(NotImplementedError):
            Fetcher().fetch("https://example.test/")

    def test_implementations_are_fetchers(self) -> None:
        """
        Check that the network fetcher and the test stand-in both implement the interface.
        """
        self.assertIsInstance(DiscoveryFetcher(), Fetcher)
        self.assertIsInstance(RecordingFetcher(""), Fetcher)
