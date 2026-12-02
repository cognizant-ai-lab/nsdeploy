class FakeHttpResponse:
    """The slice of an HTTP response that a reader uses: a body, read in a with-block.

    Stands in for what `urllib.request.urlopen` returns, so a test can answer a request
    without a network.
    """

    def __init__(self, body: bytes) -> None:
        """
        Answer with `body`.

        :param body: The bytes to answer with.
        """
        self._body: bytes = body

    def __enter__(self) -> "FakeHttpResponse":
        """
        Enter the with-block.

        :return: This response.
        """
        return self

    def __exit__(self, *_unused: object) -> bool:
        """
        Leave the with-block.

        :param _unused: The exception details, which are not used.
        :return: False, so nothing is suppressed.
        """
        return False

    def read(self) -> bytes:
        """
        Read the whole body.

        :return: The body.
        """
        return self._body
