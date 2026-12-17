import re
from typing import List


class SubdomainNames:
    """
    Maps agent-network names to DNS labels and public origins under a shared base domain.

    Each network served through the subdomain gateway gets one DNS label. The label is stable:
    the same network name always gives the same label, so links that other sites hold stay valid.
    """

    DNS_LABEL_RE: re.Pattern[str] = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

    @staticmethod
    def network_slug(network: str) -> str:
        """
        Return a stable DNS label for an agent-network name.

        A DNS label holds only lowercase letters, digits and hyphens, does not start or end with a
        hyphen, and is 1 to 63 characters long. Every other character in the name becomes a hyphen.

        Examples:
            "Harbor_Town Hall"  ->  "harbor-town-hall"
            "  Café__Bar!! "    ->  "caf-bar"   (the non-ASCII "é" is not a valid label character)
            "___"               ->  ValueError  (nothing is left after the hyphens are removed)

        :param network: The agent-network name.
        :return: The DNS label.
        :raises ValueError: If the name cannot be converted to a valid DNS label.
        """
        # Remove surrounding spaces and use lowercase, because DNS names are not case-sensitive.
        stripped: str = network.strip()
        lowered: str = stripped.lower()
        # Python names use "_", which is not permitted in a DNS label.
        hyphenated: str = lowered.replace("_", "-")
        # Replace each run of other characters (spaces, punctuation, non-ASCII letters) with one hyphen.
        replaced: str = re.sub(r"[^a-z0-9-]+", "-", hyphenated)
        # Merge adjacent hyphens, e.g. from "a__b" or "a - b", into one.
        collapsed: str = re.sub(r"-+", "-", replaced)
        # A label must not start or end with a hyphen.
        slug: str = collapsed.strip("-")
        # The result can still be empty or longer than 63 characters.
        if not SubdomainNames.DNS_LABEL_RE.fullmatch(slug):
            raise ValueError(f"network name cannot be converted to a DNS label: {network!r}")
        return slug

    @staticmethod
    def normalize_base_domain(base_domain: str) -> str:
        """
        Normalize and validate a shared base domain.

        :param base_domain: The domain suffix, e.g. "agents.example.com".
        :return: The lowercased domain without a trailing dot.
        :raises ValueError: If the domain has a scheme, path or port, or has an invalid label.
        """
        stripped: str = base_domain.strip()
        lowered: str = stripped.lower()
        domain: str = lowered.rstrip(".")
        if "://" in domain or "/" in domain or ":" in domain:
            raise ValueError("base domain must be a hostname without a scheme, path, or port")
        if not domain:
            raise ValueError(f"invalid base domain: {base_domain!r}")
        labels: List[str] = domain.split(".")
        label: str
        # Each dot-separated part of the domain must be a valid DNS label.
        for label in labels:
            if not SubdomainNames.DNS_LABEL_RE.fullmatch(label):
                raise ValueError(f"invalid base domain: {base_domain!r}")
        return domain

    @staticmethod
    def public_origin(network: str, base_domain: str, *, scheme: str = "http", port: int | None = None) -> str:
        """
        Return the public origin of a network served under the base domain.

        :param network: The agent-network name.
        :param base_domain: The shared domain suffix.
        :param scheme: The public scheme, "http" or "https".
        :param port: The public port, or None for the scheme default.
        :return: The origin string, e.g. "https://my-net.agents.example.com".
        :raises ValueError: If the scheme, network name or base domain is invalid.
        """
        scheme = scheme.lower()
        if scheme not in {"http", "https"}:
            raise ValueError("public scheme must be http or https")
        slug: str = SubdomainNames.network_slug(network)
        domain: str = SubdomainNames.normalize_base_domain(base_domain)
        host: str = f"{slug}.{domain}"
        default_port: int = 80 if scheme == "http" else 443
        suffix: str = f":{port}" if port is not None and port != default_port else ""
        return f"{scheme}://{host}{suffix}"
