import unittest
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.actions.open_api_action_builder import OpenApiActionBuilder
from tests.actions.discovery_samples import DiscoverySamples


class TestOpenApiActionBuilder(unittest.TestCase):
    """
    Tests for converting OpenAPI 3 operations into action descriptions.
    """

    def test_openapi_public_schema_and_safety_exclusions(self) -> None:
        """
        Check that public operations convert and secured or unsupported ones become issues.
        """
        spec: Dict[str, Any] = DiscoverySamples.spec()
        spec.get("paths")["/admin"] = {"post": {"security": [{"key": []}]}}
        schema: Dict[str, str] = {"type": "string", "pattern": "^abc$"}
        spec.get("paths")["/unsupported"] = {"get": {"parameters": [{"name": "x", "in": "query", "schema": schema}]}}
        issues: List[Dict[str, Any]] = []
        actions: List[Dict[str, Any]] = OpenApiActionBuilder.build_all(spec, "spec.json", issues)
        self.assertEqual(len(actions), 3)
        self.assertEqual(len(issues), 2)
        self.assertEqual(actions[0].get("request").get("jsonFields"), ["data"])
        self.assertEqual(actions[1].get("inputSchema").get("required"), ["id"])
        self.assertEqual(actions[2].get("effect"), "irreversible")

    def test_a_specification_that_is_not_openapi_3_is_refused(self) -> None:
        """
        Check that a Swagger 2 document raises ValueError.
        """
        with self.assertRaisesRegex(ValueError, "OpenAPI 3"):
            OpenApiActionBuilder.build_all({"swagger": "2.0"}, "spec.json", [])

    def test_a_malformed_operation_becomes_an_issue(self) -> None:
        """
        Check that an operation with a malformed server or parameter is excluded with a reason.
        """
        spec: Dict[str, Any] = {"openapi": "3.0.0", "servers": [{"url": "https://api.test"}], "paths": {
            "/a": {"get": {"servers": ["https://api.test"]}},
            "/b": {"get": {"parameters": [{"in": "query", "schema": {"type": "string"}}]}},
            "/c": {"get": {"parameters": [{"$ref": "#/components/missing"}]}},
        }}
        issues: List[Dict[str, Any]] = []
        self.assertEqual(OpenApiActionBuilder.build_all(spec, "spec.json", issues), [])
        operations: List[str] = []
        issue: Dict[str, Any]
        # Collect the label of each excluded operation.
        for issue in issues:
            operations.append(issue.get("operation"))
        self.assertEqual(operations, ["GET /a", "GET /b", "GET /c"])

    def test_a_local_reference_is_resolved(self) -> None:
        """
        Check that a "$ref" chain is followed, with "~1" read as "/".
        """
        spec: Dict[str, Any] = {"components": {"schemas": {"a/b": {"$ref": "#/components/schemas/c"},
                                                           "c": {"type": "string"}}}}
        resolved: Dict[str, Any] = OpenApiActionBuilder.resolve_ref({"$ref": "#/components/schemas/a~1b"}, spec)
        self.assertEqual(resolved, {"type": "string"})

    def test_a_remote_or_recursive_reference_is_refused(self) -> None:
        """
        Check that a non-local reference and a reference loop raise ValueError.
        """
        with self.assertRaisesRegex(ValueError, "local"):
            OpenApiActionBuilder.resolve_ref({"$ref": "https://other.test/spec.json#/x"}, {})
        loop: Dict[str, Any] = {"x": {"$ref": "#/x"}}
        with self.assertRaisesRegex(ValueError, "Recursive"):
            OpenApiActionBuilder.resolve_ref({"$ref": "#/x"}, loop)

    def test_a_scalar_schema_keeps_only_supported_keys(self) -> None:
        """
        Check that documentation keys and numeric formats are dropped and email is kept.
        """
        reduced: Dict[str, Any] = OpenApiActionBuilder.scalar_schema(
            {"type": "integer", "format": "int64", "example": 3, "minimum": 1}, {})
        self.assertEqual(reduced, {"type": "integer", "minimum": 1})
        email: Dict[str, Any] = OpenApiActionBuilder.scalar_schema({"type": "string", "format": "email"}, {})
        self.assertEqual(email, {"type": "string", "format": "email"})


if __name__ == "__main__":
    unittest.main()
