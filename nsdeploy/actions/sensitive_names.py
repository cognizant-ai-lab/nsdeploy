import re


class SensitiveNames:
    """
    Recognizes field, parameter and path names that suggest credentials or payment data.

    Discovery never offers an action that would make an agent send such a value.
    """

    PATTERN: re.Pattern[str] = re.compile(
        r"password|passwd|secret|token|authorization|api.?key|credit.?card|card.?number|cvv", re.I)

    @staticmethod
    def is_sensitive(name: str) -> bool:
        """
        Tell whether a name suggests a credential or payment value.

        :param name: The field, parameter or path name.
        :return: True if any part of the name matches a sensitive word.
        """
        return SensitiveNames.PATTERN.search(name) is not None
