import socketserver

from typing_extensions import override


class SplittingBackendHandler(socketserver.StreamRequestHandler):
    """
    Test backend that tries to smuggle extra headers and a second response through the gateway.

    Its raw response holds a bare CR in the status line, a folded header and a header with a NUL.
    """

    @override
    def handle(self) -> None:
        """
        Read the request head, then send the malformed response.
        """
        # Skip the request line and headers up to the blank line.
        while self.rfile.readline() not in (b"\r\n", b"\n", b""):
            pass
        self.wfile.write(
            b"HTTP/1.1 200 OK\rSet-Cookie: reason=injected\r\n"
            b"X-Folded: first\r\n second\r\n"
            b"X-Ctl: bad\x00value\r\n"
            b"X-Safe: kept\r\n"
            b"Content-Length: 2\r\n"
            b"\r\n"
            b"ok"
        )
