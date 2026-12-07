import unittest

from nsdeploy.gateway.subdomain_names import SubdomainNames


class TestSubdomainNames(unittest.TestCase):
    """
    Tests for the mapping of network names to DNS labels and public origins.
    """

    def test_a_network_name_gives_a_stable_dns_label(self) -> None:
        """
        Check that case, underscores and spaces map to one lowercase label.
        """
        self.assertEqual(SubdomainNames.network_slug("Harbor_Town Hall"), "harbor-town-hall")

    def test_a_name_without_label_characters_is_rejected(self) -> None:
        """
        Check that a name with no usable character raises ValueError.
        """
        with self.assertRaisesRegex(ValueError, "DNS label"):
            SubdomainNames.network_slug("___")

    def test_the_base_domain_is_normalized(self) -> None:
        """
        Check that the base domain is lowercased and loses its trailing dot.
        """
        self.assertEqual(SubdomainNames.normalize_base_domain(" Agents.Example.COM. "), "agents.example.com")

    def test_a_base_domain_with_a_scheme_or_port_is_rejected(self) -> None:
        """
        Check that a scheme, a path or a port in the base domain raises ValueError.
        """
        value: str
        # Each value is a URL part that a base domain must not hold.
        for value in ("https://agents.example.com", "agents.example.com/x", "localhost:8080"):
            with self.assertRaisesRegex(ValueError, "without a scheme"):
                SubdomainNames.normalize_base_domain(value)

    def test_a_base_domain_with_an_invalid_label_is_rejected(self) -> None:
        """
        Check that an empty domain or an empty label raises ValueError.
        """
        value: str
        # Each value has no valid label in one position.
        for value in ("", "agents..example.com", "-agents.example.com"):
            with self.assertRaisesRegex(ValueError, "invalid base domain"):
                SubdomainNames.normalize_base_domain(value)

    def test_the_public_origin_omits_the_default_port(self) -> None:
        """
        Check that the origin names a port only when it is not the default for the scheme.
        """
        self.assertEqual(
            SubdomainNames.public_origin("Harbor_Town Hall", "agents.example.com", scheme="https", port=443),
            "https://harbor-town-hall.agents.example.com",
        )
        self.assertEqual(
            SubdomainNames.public_origin("Harbor_Town Hall", "localhost", port=8080),
            "http://harbor-town-hall.localhost:8080",
        )

    def test_a_public_scheme_other_than_http_is_rejected(self) -> None:
        """
        Check that a scheme other than http or https raises ValueError.
        """
        with self.assertRaisesRegex(ValueError, "http or https"):
            SubdomainNames.public_origin("alpha", "localhost", scheme="ftp")


if __name__ == "__main__":
    unittest.main()
