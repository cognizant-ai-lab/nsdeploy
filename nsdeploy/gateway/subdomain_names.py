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

        :param network: The agent-network name.
        :return: The DNS label, e.g. "harbor-town-hall" for "Harbor_Town Hall".
        :raises ValueError: If the name cannot be converted to a valid DNS label.
        """
        slug: str = re.sub(r"[^a-z0-9-]+", "-", network.strip().lower().replace("_", "-"))
        slug = re.sub(r"-+", "-", slug).strip("-")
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
        domain: str = base_domain.strip().lower().rstrip(".")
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
