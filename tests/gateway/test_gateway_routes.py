import unittest
from typing import Dict

from nsdeploy.gateway.gateway_routes import GatewayRoutes


class TestGatewayRoutes(unittest.TestCase):
    """
    Tests for parsing route assignments and finding the backend for a Host header.
    """

    def test_routes_are_keyed_by_dns_label(self) -> None:
        """
        Check that each network maps to its label and the backend loses its trailing slash.
        """
        routes: Dict[str, str] = GatewayRoutes.parse(["alpha_network=http://127.0.0.1:9001/", "beta=https://b.test"])
        self.assertEqual(routes, {"alpha-network": "http://127.0.0.1:9001", "beta": "https://b.test"})

    def test_two_networks_with_the_same_label_are_rejected(self) -> None:
        """
        Check that two network names that map to one subdomain raise ValueError.
        """
        with self.assertRaisesRegex(ValueError, "both map to subdomain"):
            GatewayRoutes.parse([
                "foo_bar=http://127.0.0.1:9001",
                "foo-bar=http://127.0.0.1:9002",
            ])

    def test_a_backend_that_is_not_a_plain_origin_is_rejected(self) -> None:
        """
        Check that a backend with a path, a query or a non-http scheme raises ValueError.
        """
        value: str
        # Each value names a backend that is not an http(s) origin.
        for value in ("a=http://127.0.0.1:9001/path", "a=http://127.0.0.1:9001?x=1", "a=ftp://127.0.0.1"):
            with self.assertRaisesRegex(ValueError, "route backend"):
                GatewayRoutes.parse([value])

    def test_a_malformed_or_missing_assignment_is_rejected(self) -> None:
        """
        Check that an assignment without "=" and an empty list raise ValueError.
        """
        with self.assertRaisesRegex(ValueError, "NETWORK="):
            GatewayRoutes.parse(["alpha"])
        with self.assertRaisesRegex(ValueError, "at least one"):
            GatewayRoutes.parse([])

    def test_the_target_is_found_by_the_subdomain_of_the_host(self) -> None:
        """
        Check that the host's subdomain selects the backend, with or without a port and in any case.
        """
        table: GatewayRoutes = GatewayRoutes("Agents.Test", {"alpha": "http://127.0.0.1:9001"})
        self.assertEqual(table.get_domain(), "agents.test")
        self.assertEqual(table.target_for_host("alpha.agents.test"), "http://127.0.0.1:9001")
        self.assertEqual(table.target_for_host("ALPHA.agents.test:8080"), "http://127.0.0.1:9001")

    def test_a_host_outside_the_table_has_no_target(self) -> None:
        """
        Check that an unknown subdomain, another domain and a malformed host give None.
        """
        table: GatewayRoutes = GatewayRoutes("agents.test", {"alpha": "http://127.0.0.1:9001"})
        self.assertIsNone(table.target_for_host("beta.agents.test"))
        self.assertIsNone(table.target_for_host("alpha.other.test"))
        self.assertIsNone(table.target_for_host("agents.test"))
        self.assertIsNone(table.target_for_host("[bad"))

    def test_the_routes_accessor_returns_a_copy(self) -> None:
        """
        Check that changing the returned routes does not change the table.
        """
        table: GatewayRoutes = GatewayRoutes("agents.test", {"alpha": "http://127.0.0.1:9001"})
        routes: Dict[str, str] = table.get_routes()
        routes["beta"] = "http://127.0.0.1:9002"
        self.assertIsNone(table.target_for_host("beta.agents.test"))


if __name__ == "__main__":
    unittest.main()
