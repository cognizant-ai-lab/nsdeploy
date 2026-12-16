import hashlib
import re
from urllib.parse import urlsplit


class ActionNames:
    """
    Builds the names of discovered actions.

    A name is readable, because a publisher enables actions by name, and unique, because two
    operations on the same path with different methods or URLs must not share a name.
    """

    MAX_PATH_CHARACTERS: int = 45

    @staticmethod
    def build_names(method: str, url: str) -> str:
        """
        Build a readable, unique action name from a method and URL.

        Example: ("POST", "https://api.test/orders/new") -> "post_orders_new_" + 8 hex digits.

        :param method: The HTTP method.
        :param url: The URL of the operation.
        :return: The action name.
        """
        url_path: str = urlsplit(url).path
        # Replace each run of characters that are not letters or digits with "_".
        words: str = re.sub(r"[^a-zA-Z0-9]+", "_", url_path).strip("_")
        readable: str = words[:ActionNames.MAX_PATH_CHARACTERS] or "root"
        # The digest keeps names unique when two URLs give the same readable part.
        digest: str = hashlib.sha256(f"{method} {url}".encode()).hexdigest()[:8]
        return f"{method.lower()}_{readable}_{digest}"
