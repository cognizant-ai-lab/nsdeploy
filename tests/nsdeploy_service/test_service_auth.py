import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import Optional
from unittest import mock

from fastapi.testclient import TestClient

from nsdeploy_service.app import create_app
from nsdeploy_service.config import Settings


class TestServiceAuth(unittest.TestCase):
    """
    Check the deployment service's documented and enforced bearer authentication.
    """

    TOKEN: str = "test-api-token"

    def _client(self, api_token: str) -> TestClient:
        """
        Build a client using an isolated service work directory.

        :param api_token: The configured token or an empty string to disable authentication.
        :return: A client for the real application.
        """
        work = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with; cleaned up by addCleanup
        self.addCleanup(work.cleanup)
        return TestClient(create_app(Settings(work_root=Path(work.name), api_token=api_token)))

    def test_openapi_declares_security_on_token_gated_routes(self) -> None:
        """
        Expose a bearer scheme to Swagger and apply it to token-gated operations only.
        """
        with self._client(self.TOKEN) as client:
            response = client.get("/openapi.json")
            self.assertEqual(response.status_code, 200)
            schema: Dict[str, Any] = response.json()
            scheme: Dict[str, Any] = schema.get("components", {}).get("securitySchemes", {}).get("HTTPBearer", {})
            self.assertEqual(scheme.get("type"), "http")
            self.assertEqual(scheme.get("scheme"), "bearer")
            self.assertNotIn(self.TOKEN, response.text)
            paths: Dict[str, Any] = schema.get("paths", {})
            path: str
            method: str
            # Cover the protected operations used in the reported issue and a write operation.
            for path, method in (("/deployments", "get"), ("/deployments/{deployment_id}/bundle", "get"),
                                 ("/deployments/raw", "post"), ("/settings", "post")):
                with self.subTest(path=path, method=method):
                    self.assertEqual(paths.get(path, {}).get(method, {}).get("security"), [{"HTTPBearer": []}])
            self.assertNotIn("security", schema)
            self.assertNotIn("security", paths.get("/health", {}).get("get", {}))
            self.assertEqual(client.get("/docs").status_code, 200)
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/app/assets/js/main.js").status_code, 200)

    def test_configured_token_keeps_the_existing_auth_contract(self) -> None:
        """
        Preserve status and error detail for invalid credentials, and accept valid bearer credentials.
        """
        with self._client(self.TOKEN) as client:
            value: Optional[str]
            # Missing, empty, wrong-scheme and incorrect tokens use the service's existing error response.
            for value in (None, "Bearer", "Basic " + self.TOKEN, "Bearer incorrect"):
                with self.subTest(value=value):
                    headers: Dict[str, str] = {} if value is None else {"Authorization": value}
                    response = client.get("/deployments", headers=headers)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.json(), {"detail": "a valid bearer token is required"})
            self.assertEqual(client.get("/deployments", headers={"Authorization": f"Bearer {self.TOKEN}"}).status_code,
                             200)
            response = client.get("/deployments", headers={"Authorization": f"bEaReR  {self.TOKEN} "})
            self.assertEqual(response.status_code, 200)

    def test_token_can_be_enabled_without_restarting(self) -> None:
        """
        Keep token-free operation and immediate enforcement of a token saved through the settings API.
        """
        with self._client("") as client:
            self.assertEqual(client.get("/deployments").status_code, 200)
            self.assertEqual(client.get("/deployments", headers={"Authorization": "Basic ignored"}).status_code, 200)
            # Save to the live settings without altering the checkout's .env or the process environment.
            with mock.patch("nsdeploy_service.app.envfile.write_env_values"), mock.patch.dict(os.environ):
                response = client.post("/settings", json={"nsdeploy_api_token": self.TOKEN})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(client.get("/deployments").status_code, 401)
                self.assertEqual(client.get("/deployments",
                                            headers={"Authorization": f"Bearer {self.TOKEN}"}).status_code, 200)
