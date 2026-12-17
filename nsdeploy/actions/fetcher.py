from abc import abstractmethod
from typing import Any
from typing import Dict
from typing import Optional

from leaf_common.utils.interface import interface


@interface
class Fetcher:
    """
    Interface for reading one URL during action discovery and CORS probing.

    `ActionDiscovery` and `CorsProbe` take a `Fetcher` so tests can replace the network read.
    `DiscoveryFetcher` is the network implementation.
    """

    @abstractmethod
    def fetch(self, url: str, method: str = "GET",
              headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        Fetch one URL.

        :param url: The URL to fetch.
        :param method: The HTTP method to use.
        :param headers: Optional extra request headers.
        :return: A dictionary describing the response, with the keys:
            "body" (str): The decoded response body text.
            "headers" (Dict[str, str]): The response headers, by header name.
            "status" (int): The HTTP status code.
        :raises ValueError: If the URL cannot be read.
        :raises OSError: If the connection fails.
        :raises NotImplementedError: If the implementation does not override this method.
        """
        raise NotImplementedError
