from http.client import HTTPResponse
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from typing import Union
from urllib.error import HTTPError
from urllib.request import OpenerDirector
from urllib.request import Request
from urllib.request import build_opener

from typing_extensions import override

from nsdeploy.actions.fetcher import Fetcher
from nsdeploy.actions.no_redirect import NoRedirect
from nsdeploy.actions.public_url import PublicUrl


class DiscoveryFetcher(Fetcher):
    """
    Reads one public URL for action discovery.

    The read is bounded: no redirect is followed, and a response larger than MAX_BYTES is refused.
    `ActionDiscovery` uses it unless the caller passes another `Fetcher`.
    """

    MAX_BYTES: int = 2_000_000
    TIMEOUT_SECONDS: int = 20
    USER_AGENT: str = "Mozilla/5.0 (compatible; nsdeploy-discovery/1)"

    @override
    def fetch(self, url: str, method: str = "GET",
              headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        Fetch a public URL without following redirects, bounded to MAX_BYTES.

        :param url: The URL to fetch.
        :param method: The HTTP method to use.
        :param headers: Optional extra request headers.
        :return: A dictionary describing the response, with the keys:
            "body" (str): The response body, decoded as UTF-8 and at most MAX_BYTES long.
            "headers" (Dict[str, str]): The response headers, by header name.
            "status" (int): The HTTP status code; for OPTIONS, an error status is returned rather than raised.
        :raises ValueError: On a non-public URL, an HTTP error (except for OPTIONS) or an oversized response.
        """
        PublicUrl.check(url)
        request_headers: Dict[str, str] = {"User-Agent": DiscoveryFetcher.USER_AGENT}
        if headers:
            request_headers.update(headers)
        request: Request = Request(url, method=method, headers=request_headers)
        opener: OpenerDirector = build_opener(NoRedirect)
        response: Union[HTTPResponse, HTTPError]
        try:
            response = opener.open(request, timeout=DiscoveryFetcher.TIMEOUT_SECONDS)
        except HTTPError as exc:
            # A CORS preflight answer is evidence even when its status is an error.
            if method != "OPTIONS":
                raise ValueError(f"HTTP {exc.code} reading {url}") from exc
            response = exc
        data: bytes = b""
        with response:
            # Read one byte more than the limit, to tell a full response from a cut one.
            data = response.read(DiscoveryFetcher.MAX_BYTES + 1)
            if len(data) > DiscoveryFetcher.MAX_BYTES:
                raise ValueError("Discovery response exceeds 2 MB.")
            header_items: List[Tuple[str, str]] = response.headers.items()
            response_headers: Dict[str, str] = dict(header_items)
            return {
                "body": data.decode("utf-8"),
                "headers": response_headers,
                "status": response.status,
            }
