from http.client import HTTPMessage
from typing import IO
from typing import NoReturn
from urllib.request import HTTPRedirectHandler
from urllib.request import Request

from typing_extensions import override


class NoRedirect(HTTPRedirectHandler):
    """
    Redirect handler that refuses every redirect so discovery reads only the supplied URL.
    """

    @override
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments  # base-class signature
    def redirect_request(self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage,
                         newurl: str) -> NoReturn:
        """
        Refuse the redirect.

        :param req: The original request.
        :param fp: The response file object.
        :param code: The HTTP status code.
        :param msg: The HTTP status message.
        :param headers: The response headers.
        :param newurl: The redirect target URL.
        :return: Never returns.
        :raises ValueError: Always, because discovery does not follow redirects.
        """
        raise ValueError("Discovery does not follow redirects; supply the final URL.")
