import http
import re
from typing import Optional
from typing import Set
from typing import Tuple


class HeaderSanitizer:
    """
    Decides which parts of a backend response the subdomain gateway may relay to the client.

    A backend is not trusted to produce a well-formed response. A CR, LF or other control
    character in a reason phrase or header could split the response the gateway sends, so
    such values are replaced or dropped.
    """

    # Headers that describe one connection, not the message (RFC 9110 section 7.6.1).
    HOP_BY_HOP_HEADERS: Set[str] = {
        "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
        "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
    }
    HEADER_NAME_RE: re.Pattern[str] = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")  # RFC 9110 token
    CTL_RE: re.Pattern[str] = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")  # control characters except HTAB

    @staticmethod
    def is_hop_by_hop(name: str) -> bool:
        """
        Tell whether a header applies only to one connection and must not be forwarded.

        :param name: The header name, in any case.
        :return: True if the header is hop-by-hop.
        """
        return name.lower() in HeaderSanitizer.HOP_BY_HOP_HEADERS

    @staticmethod
    def safe_reason(status: int, reason: Optional[str]) -> str:
        """
        Return a backend reason phrase that cannot split the status line.

        :param status: The response status code.
        :param reason: The backend reason phrase, or None.
        :return: The backend phrase if it is safe, else the standard phrase for the status, else "".
        """
        if reason and not HeaderSanitizer.CTL_RE.search(reason):
            return reason
        known: http.HTTPStatus
        try:
            known = http.HTTPStatus(status)
            return known.phrase
        except ValueError:
            return ""

    @staticmethod
    def safe_header(name: str, value: str) -> Optional[Tuple[str, str]]:
        """
        Return a CR/LF-free backend header.

        :param name: The header name.
        :param value: The header value.
        :return: The header name and the unfolded value, or None if it cannot be forwarded safely.
        """
        if not HeaderSanitizer.HEADER_NAME_RE.fullmatch(name):
            return None
        # Unfold obsolete line folding (RFC 9112 section 5.2) into a single space.
        joined: str = re.sub(r"\r?\n[ \t]+", " ", value)
        unfolded: str = joined.strip()
        if HeaderSanitizer.CTL_RE.search(unfolded):
            return None
        return name, unfolded
