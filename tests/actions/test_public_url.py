import unittest

from nsdeploy.actions.public_url import PublicUrl


class TestPublicUrl(unittest.TestCase):
    """
    Tests for the URL checks of action discovery.
    """

    def test_a_public_url_is_returned_unchanged(self) -> None:
        """
        Check that an HTTPS URL with a path and query passes.
        """
        self.assertEqual(PublicUrl.check("https://forms.test/a?b=1"), "https://forms.test/a?b=1")

    def test_an_unacceptable_url_is_refused(self) -> None:
        """
        Check that other schemes, credentials, fragments and backslashes raise ValueError.
        """
        value: str
        # Each value breaks one rule.
        for value in ("ftp://forms.test/", "https://user:pw@forms.test/", "https://forms.test/#x",
                      "https://forms.test\\@other.test/", "/relative"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                PublicUrl.check(value)

    def test_the_origin_keeps_scheme_host_and_port(self) -> None:
        """
        Check that the origin drops the path and keeps the port.
        """
        self.assertEqual(PublicUrl.origin("http://forms.test:8080/a/b"), "http://forms.test:8080")


if __name__ == "__main__":
    unittest.main()
