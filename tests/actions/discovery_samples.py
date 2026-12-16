import json
from pathlib import Path
from typing import Any
from typing import Dict


class DiscoverySamples:
    """
    Sample inputs shared by the action discovery tests.
    """

    # A native form with radio and checkbox choices, a time field, a text area and an unnamed button.
    FORM: str = ('<form action="/post" method="post"><input name="size" type="radio" value="small">'
                 '<input name="size" type="radio" value="large"><input name="topping" type="checkbox" value="cheese">'
                 '<input name="topping" type="checkbox" value="onion">'
                 '<input name="delivery" type="time" min="11:00" max="21:00" step="900">'
                 '<textarea name="comments"></textarea><button>Submit</button></form>')

    @staticmethod
    def spec() -> Dict[str, Any]:
        """
        Load a fresh copy of the example OpenAPI specification.

        :return: The parsed specification, which the caller may change.
        """
        path: Path = Path(__file__).parent.parent.parent / "examples/actions/restful-api.openapi.json"
        return json.loads(path.read_text(encoding="utf-8"))
