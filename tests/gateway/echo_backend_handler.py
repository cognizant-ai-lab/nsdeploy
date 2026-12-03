import json
import socket
from http.server import BaseHTTPRequestHandler
from socketserver import BaseServer
from typing import Any
from typing import Tuple

from typing_extensions import override


class EchoBackendHandler(BaseHTTPRequestHandler):
    """
    Test backend that answers each request with its own name and what it received from the gateway.

    The name is bound with `functools.partial`, so two backends can be told apart.
    """

    def __init__(self, request: socket.socket, client_address: Tuple[str, int], server: BaseServer, *,
                 backend_name: str) -> None:
        """
        Handle one connection.

        :param request: The client socket.
        :param client_address: The client address.
        :param server: The server that accepted the connection.
        :param backend_name: The name this backend reports.
        """
        # Set before the base constructor, because the base constructor handles the request.
        self._backend_name: str = backend_name
        super().__init__(request, client_address, server)

    @override
    def log_message(self, format: str, *args: Any) -> None:  # pylint: disable=redefined-builtin; base API name
        """
        Discard the per-request access log.

        :param format: The log format string.
        :param args: The format arguments.
        """

    def _reply(self, body: bytes = b"") -> None:
        """
        Send the echo response.

        :param body: The request body to echo.
        """
        payload: bytes = json.dumps({
            "backend": self._backend_name,
            "host": self.headers.get("Host"),
            "forwarded_host": self.headers.get("X-Forwarded-Host"),
            "body": body.decode("utf-8"),
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # pylint: disable=invalid-name; BaseHTTPRequestHandler API
        """
        Echo a GET request.
        """
        self._reply()

    def do_POST(self) -> None:  # pylint: disable=invalid-name; BaseHTTPRequestHandler API
        """
        Echo a POST request with its body.
        """
        length: int = int(self.headers.get("Content-Length", 0) or 0)
        self._reply(self.rfile.read(length))
