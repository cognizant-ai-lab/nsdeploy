from urllib.parse import SplitResult
from urllib.parse import urlsplit


class PublicUrl:
    """
    Checks the URLs that action discovery reads and compares their origins.

    Discovery reads only public HTTP(S) URLs. A URL that carries credentials or a fragment, or that
    holds a backslash that browsers and Python parse differently, is refused.
    """

    @staticmethod
    def check(value: str) -> str:
        """
        Validate that a URL is a public HTTP(S) URL without credentials or fragments.

        :param value: The URL to validate.
        :return: The unchanged URL.
        :raises ValueError: If the URL is not an acceptable public HTTP(S) URL.
        """
        parts: SplitResult = urlsplit(value)
        # Refuse a URL that is not HTTP(S), has no host, or has credentials, a fragment or a backslash.
        # pylint: disable-next=too-many-boolean-expressions  # flat validation list
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
                or parts.fragment or "\\" in value):
            raise ValueError("Action sources require HTTP(S) URLs without credentials or fragments.")
        return value

    @staticmethod
    def origin(value: str) -> str:
        """
        Return the scheme and network location of a public URL.

        :param value: The URL to inspect.
        :return: The origin string, e.g. "https://example.com".
        :raises ValueError: If the URL is not an acceptable public HTTP(S) URL.
        """
        checked: str = PublicUrl.check(value)
        parts: SplitResult = urlsplit(checked)
        return f"{parts.scheme}://{parts.netloc}"
