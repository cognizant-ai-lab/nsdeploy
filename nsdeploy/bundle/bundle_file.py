from typing import Union


class BundleFile:
    """
    Holds one file of a site bundle: its path relative to the bundle directory and its content.

    Components return bundle files instead of writing them, so that the full file list of a bundle is known before
    anything is written. Only `BundleWriter` writes them to disk.
    """

    def __init__(self, path: str, content: Union[str, bytes]) -> None:
        """
        Make a bundle file.

        :param path: The `/`-separated path relative to the bundle directory.
        :param content: The file content. Text is encoded as UTF-8.
        """
        self._path: str = path
        self._content: bytes = content.encode("utf-8") if isinstance(content, str) else content

    def get_path(self) -> str:
        """
        Return the path of the file.

        :return: The `/`-separated path relative to the bundle directory.
        """
        return self._path

    def get_content(self) -> bytes:
        """
        Return the content of the file.

        :return: The file bytes.
        """
        return self._content
