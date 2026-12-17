import urllib.parse
from typing import Dict
from typing import Iterable
from typing import Mapping
from typing import Optional

from nsdeploy.gateway.subdomain_names import SubdomainNames


class GatewayRoutes:
    """
    The routing table of the subdomain gateway: a base domain and one backend origin per subdomain.

    It answers one question for a request: which backend serves the host the client asked for.
    """

    def __init__(self, base_domain: str, routes: Mapping[str, str]) -> None:
        """
        Create a routing table.

        :param base_domain: The shared domain suffix, e.g. "agents.example.com".
        :param routes: The mapping of subdomain label to backend origin.
        :raises ValueError: If the base domain is invalid.
        """
        self._domain: str = SubdomainNames.normalize_base_domain(base_domain)
        self._routes: Dict[str, str] = dict(routes)

    @staticmethod
    def parse(values: Iterable[str]) -> Dict[str, str]:
        """
        Parse repeated NETWORK=http(s)://backend route assignments.

        :param values: The route assignments.
        :return: The mapping of subdomain label to backend origin, without a trailing "/".
        :raises ValueError: If an assignment is malformed, two networks map to the same label,
            a backend is not a plain http(s) origin, or no assignment is given.
        """
        routes: Dict[str, str] = {}
        owners: Dict[str, str] = {}
        value: str
        stripped_target: str
        # Each assignment adds one subdomain to the table.
        for value in values:
            network: str
            separator: str
            target: str
            network, separator, target = value.partition("=")
            if not separator or not network.strip() or not target.strip():
                raise ValueError(f"route must be NETWORK=http(s)://backend, got: {value}")
            network = network.strip()
            slug: str = SubdomainNames.network_slug(network)
            owner: Optional[str] = owners.get(slug)
            if owner is not None and owner != network:
                raise ValueError(f"network names {owner!r} and {network!r} both map to subdomain {slug!r}")
            stripped_target = target.strip()
            parsed: urllib.parse.SplitResult = urllib.parse.urlsplit(stripped_target)
            # pylint: disable-next=too-many-boolean-expressions  # flat validation list
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.query or parsed.fragment):
                raise ValueError(f"route backend must be an http(s) origin, got: {target}")
            if parsed.path not in {"", "/"}:
                raise ValueError(f"route backend must not contain a path, got: {target}")
            owners[slug] = network
            routes[slug] = stripped_target.rstrip("/")
        if not routes:
            raise ValueError("at least one --route is required")
        return routes

    def get_domain(self) -> str:
        """
        Return the normalized base domain.

        :return: The base domain.
        """
        return self._domain

    def get_routes(self) -> Dict[str, str]:
        """
        Return a copy of the routing table.

        :return: The mapping of subdomain label to backend origin.
        """
        return dict(self._routes)

    def target_for_host(self, raw_host: str) -> Optional[str]:
        """
        Return the backend origin for the value of a Host header.

        :param raw_host: The Host header value, with or without a port.
        :return: The backend origin, or None if the host is not a routed subdomain of the base domain.
        """
        host: str = ""
        host_parts: urllib.parse.SplitResult
        try:
            host_parts = urllib.parse.urlsplit(f"//{raw_host}")
            host = host_parts.hostname or ""
        except ValueError:
            return None
        suffix: str = f".{self._domain}"
        lower: str = host.lower()
        if not lower.endswith(suffix):
            return None
        slug: str = lower[:-len(suffix)]
        return self._routes.get(slug)
