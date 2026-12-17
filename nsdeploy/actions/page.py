from html.parser import HTMLParser
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from typing_extensions import override


class Page(HTMLParser):
    """
    HTML parser that collects forms, their controls, links and the script count of a page.

    Each form is a dictionary {"attributes": {...}, "controls": [...]}. Each control is a dictionary
    {"tag": ..., "attributes": {...}}; an option control also has the "text" it shows. No script
    on the page is executed.
    """

    CONTROL_TAGS: List[str] = ["input", "select", "textarea", "button", "option"]

    def __init__(self, text: str) -> None:
        """
        Parse the page text immediately.

        :param text: The HTML text of the page.
        """
        super().__init__(convert_charrefs=True)
        self._forms: List[Dict[str, Any]] = []
        self._links: List[str] = []
        self._scripts: int = 0
        # The form and option element that are open at the current parse position.
        self._form: Optional[Dict[str, Any]] = None
        self._option: Optional[Dict[str, Any]] = None
        self.feed(text)

    def get_forms(self) -> List[Dict[str, Any]]:
        """
        Return the forms of the page, in document order.

        :return: The parsed forms.
        """
        return self._forms

    def get_links(self) -> List[str]:
        """
        Return the href values of the page's links, in document order.

        :return: The link targets, as written in the page.
        """
        return self._links

    def get_script_count(self) -> int:
        """
        Return the number of script elements on the page.

        :return: The script count.
        """
        return self._scripts

    @override
    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        """
        Record scripts, links, forms and form controls.

        :param tag: The lowercase tag name.
        :param attrs: The list of (name, value) attribute pairs.
        """
        attributes: Dict[str, str] = {}
        name: str
        value: Optional[str]
        # An attribute without a value, e.g. "required", is recorded with the value "".
        for name, value in attrs:
            attributes[name] = value or ""
        if tag == "script":
            self._scripts += 1
        href: str = attributes.get("href", "")
        # Record each a or link element that has a target.
        if tag in ("a", "link") and href:
            self._links.append(href)
        if tag == "form":
            self._form = {"attributes": attributes, "controls": []}
            self._forms.append(self._form)
        # A control belongs to the open form; a control outside any form is ignored.
        elif self._form is not None and tag in self.CONTROL_TAGS:
            control: Dict[str, Any] = {"tag": tag, "attributes": attributes}
            controls: List[Dict[str, Any]] = self._form.get("controls")
            controls.append(control)
            if tag == "option":
                control["text"] = ""
                self._option = control

    @override
    def handle_data(self, data: str) -> None:
        """
        Accumulate the text of the current option element.

        :param data: The text data.
        """
        if self._option is not None:
            text: str = self._option.get("text")
            self._option["text"] = text + data

    @override
    def handle_endtag(self, tag: str) -> None:
        """
        Close the current form or option element.

        :param tag: The lowercase tag name.
        """
        if tag == "form":
            self._form = None
        if tag == "option":
            self._option = None
