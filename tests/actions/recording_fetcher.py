from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple


class RecordingFetcher:
    """
    Test stand-in for `DiscoveryFetcher.fetch` that answers from fixed data and records each call.

    A GET returns the body given for its exact URL, or the default body. An OPTIONS request returns
    the fixed preflight headers and status.
    """

    def __init__(self, default_body: str, bodies: Optional[Dict[str, str]] = None,
                 options_headers: Optional[Dict[str, str]] = None, options_status: int = 200) -> None:
        """
        Create the fetcher.

        :param default_body: The body of a GET to a URL that is not in bodies.
        :param bodies: The body of a GET, by exact URL.
        :param options_headers: The response headers of every OPTIONS request.
        :param options_status: The status of every OPTIONS request.
        """
        self._default_body: str = default_body
        self._bodies: Dict[str, str] = dict(bodies or {})
        self._options_headers: Dict[str, str] = dict(options_headers or {})
        self._options_status: int = options_status
        self._calls: List[Tuple[str, str]] = []

    def fetch(self, url: str, method: str = "GET",
              headers: Optional[Dict[str, str]] = None) -> Tuple[str, Dict[str, str], int]:
        """
        Answer a request and record it.

        :param url: The requested URL.
        :param method: The HTTP method.
        :param headers: The request headers, which this fetcher ignores.
        :return: A tuple of (body text, response headers, HTTP status).
        """
        del headers  # Part of the fetcher signature; the answer does not depend on it.
        self._calls.append((url, method))
        if method == "OPTIONS":
            return "", dict(self._options_headers), self._options_status
        return self._bodies.get(url, self._default_body), {}, 200

    def get_calls(self) -> List[Tuple[str, str]]:
        """
        Return the recorded calls.

        :return: The (url, method) pairs, in call order.
        """
        return list(self._calls)

    def get_methods(self) -> List[str]:
        """
        Return the methods of the recorded calls.

        :return: The methods, in call order.
        """
        methods: List[str] = []
        call: Tuple[str, str]
        # Keep only the method of each call.
        for call in self._calls:
            methods.append(call[1])
        return methods
