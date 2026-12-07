import unittest

from nsdeploy.gateway.header_sanitizer import HeaderSanitizer


class TestHeaderSanitizer(unittest.TestCase):
    """
    Tests for the checks that keep a backend response from splitting the gateway's response.
    """

    def test_hop_by_hop_headers_are_recognized_in_any_case(self) -> None:
        """
        Check that connection headers are hop-by-hop and an end-to-end header is not.
        """
        self.assertTrue(HeaderSanitizer.is_hop_by_hop("Transfer-Encoding"))
        self.assertTrue(HeaderSanitizer.is_hop_by_hop("connection"))
        self.assertFalse(HeaderSanitizer.is_hop_by_hop("Content-Length"))

    def test_a_safe_reason_phrase_is_kept(self) -> None:
        """
        Check that a reason phrase without control characters is relayed as is.
        """
        self.assertEqual(HeaderSanitizer.safe_reason(200, "Fine"), "Fine")

    def test_an_unsafe_or_missing_reason_phrase_is_replaced(self) -> None:
        """
        Check that a phrase with CR or LF, or no phrase, gives the standard phrase for the status.
        """
        self.assertEqual(HeaderSanitizer.safe_reason(200, "OK\rSet-Cookie: x=1"), "OK")
        self.assertEqual(HeaderSanitizer.safe_reason(404, None), "Not Found")
        self.assertEqual(HeaderSanitizer.safe_reason(599, "\n"), "")

    def test_a_folded_header_is_unfolded(self) -> None:
        """
        Check that obsolete line folding becomes a single space.
        """
        self.assertEqual(HeaderSanitizer.safe_header("X-Folded", "first\r\n second"), ("X-Folded", "first second"))

    def test_a_header_with_a_control_character_is_dropped(self) -> None:
        """
        Check that a value with NUL or a bare CR gives None.
        """
        self.assertIsNone(HeaderSanitizer.safe_header("X-Ctl", "bad\x00value"))
        self.assertIsNone(HeaderSanitizer.safe_header("X-Ctl", "bad\rvalue"))

    def test_a_header_with_an_invalid_name_is_dropped(self) -> None:
        """
        Check that a name that is not an RFC 9110 token gives None.
        """
        self.assertIsNone(HeaderSanitizer.safe_header("X Bad", "value"))
        self.assertIsNone(HeaderSanitizer.safe_header("X-Bad\r\nSet-Cookie", "value"))


if __name__ == "__main__":
    unittest.main()
