import functools
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from http.client import HTTPResponse
from http.server import ThreadingHTTPServer
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from unittest.case import _AssertRaisesContext

from nsdeploy.gateway.gateway_routes import GatewayRoutes
from nsdeploy.gateway.subdomain_gateway import SubdomainGateway
from tests.gateway.echo_backend_handler import EchoBackendHandler
from tests.gateway.splitting_backend_handler import SplittingBackendHandler


class TestSubdomainGateway(unittest.TestCase):
    """
    Tests for host-based routing and header sanitizing through a running gateway.
    """

    def setUp(self) -> None:
        """
        Start with no servers.
        """
        self.servers: List[ThreadingHTTPServer] = []

    def tearDown(self) -> None:
        """
        Stop every server the test started, the gateway first.
        """
        server: ThreadingHTTPServer
        # Stop in reverse start order, so the gateway stops before its backends.
        for server in reversed(self.servers):
            server.shutdown()
            server.server_close()

    def _server(self, handler: Callable[..., Any]) -> ThreadingHTTPServer:
        """
        Start a loopback server on a free port in a daemon thread.

        :param handler: The request handler class or factory.
        :return: The running server.
        """
        server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.servers.append(server)
        return server

    def _echo_backend(self, name: str) -> ThreadingHTTPServer:
        """
        Start an echo backend.

        :param name: The name the backend reports.
        :return: The running backend.
        """
        return self._server(functools.partial(EchoBackendHandler, backend_name=name))

    def test_requests_are_routed_by_host_on_one_port(self) -> None:
        """
        Check that GET and POST reach the backend of the Host subdomain, and an unknown host gets 404.
        """
        alpha: ThreadingHTTPServer = self._echo_backend("alpha")
        beta: ThreadingHTTPServer = self._echo_backend("beta")
        routes: Dict[str, str] = GatewayRoutes.parse([
            f"alpha_network=http://127.0.0.1:{alpha.server_port}",
            f"beta=http://127.0.0.1:{beta.server_port}",
        ])
        gateway: ThreadingHTTPServer = self._server(SubdomainGateway.make_handler("agents.test", routes))
        base: str = f"http://127.0.0.1:{gateway.server_port}"

        request: urllib.request.Request = urllib.request.Request(
            base + "/anything?value=1",
            headers={"Host": f"alpha-network.agents.test:{gateway.server_port}"},
        )
        response: HTTPResponse
        result: Dict[str, Any] = {}
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        self.assertEqual(result.get("backend"), "alpha")
        self.assertEqual(result.get("forwarded_host"), f"alpha-network.agents.test:{gateway.server_port}")

        request = urllib.request.Request(
            base + "/mcp", data=b'{"hello":"world"}', method="POST",
            headers={
                "Host": f"beta.agents.test:{gateway.server_port}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        self.assertEqual(result.get("backend"), "beta")
        self.assertEqual(result.get("body"), '{"hello":"world"}')

        context: _AssertRaisesContext[urllib.error.HTTPError]
        with self.assertRaises(urllib.error.HTTPError) as context:
            # pylint: disable-next=consider-using-with; raises HTTPError, closed below
            urllib.request.urlopen(urllib.request.Request(
                base + "/", headers={"Host": "unknown.agents.test"},
            ), timeout=5)
        self.assertEqual(context.exception.code, 404)
        context.exception.close()

    def test_the_health_path_answers_without_a_route(self) -> None:
        """
        Check that the health path reports the number of routes for any host.
        """
        gateway: ThreadingHTTPServer = self._server(
            SubdomainGateway.make_handler("agents.test", {"alpha": "http://127.0.0.1:9"}))
        request: urllib.request.Request = urllib.request.Request(
            f"http://127.0.0.1:{gateway.server_port}/_nsdeploy/gateway/health",
            headers={"Host": "anything.example"},
        )
        response: HTTPResponse
        result: Dict[str, Any] = {}
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        self.assertEqual(result, {"status": "ok", "routes": 1})

    def test_cr_lf_from_the_backend_response_is_not_relayed(self) -> None:
        """
        Check that no CR, LF or NUL from the backend reaches the client's status line or headers.
        """
        backend: ThreadingHTTPServer = self._server(SplittingBackendHandler)
        routes: Dict[str, str] = GatewayRoutes.parse([f"alpha=http://127.0.0.1:{backend.server_port}"])
        gateway: ThreadingHTTPServer = self._server(SubdomainGateway.make_handler("agents.test", routes))

        raw: bytes = b""
        sock: socket.socket
        with socket.create_connection(("127.0.0.1", gateway.server_port), timeout=5) as sock:
            sock.sendall(b"GET / HTTP/1.1\r\nHost: alpha.agents.test\r\nConnection: close\r\n\r\n")
            # Read until the gateway closes the connection.
            while chunk := sock.recv(65536):
                raw += chunk

        head: bytes
        body: bytes
        head, _, body = raw.partition(b"\r\n\r\n")
        lines: List[bytes] = head.split(b"\r\n")
        self.assertEqual(lines[0], b"HTTP/1.1 200 OK")
        self.assertEqual(body, b"ok")
        line: bytes
        # No relayed line may hold a control character that could split the response.
        for line in lines:
            self.assertNotIn(b"\r", line)
            self.assertNotIn(b"\n", line)
            self.assertNotIn(b"\x00", line)
            self.assertFalse(line.startswith(b"X-Ctl:"))
        self.assertNotIn(b"Set-Cookie: reason=injected", head)
        self.assertIn(b"X-Folded: first second", lines)
        self.assertIn(b"X-Safe: kept", lines)


if __name__ == "__main__":
    unittest.main()
