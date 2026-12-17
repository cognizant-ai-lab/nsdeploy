import unittest
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.actions.form_action_builder import FormActionBuilder
from nsdeploy.actions.page import Page
from tests.actions.discovery_samples import DiscoverySamples


class TestFormActionBuilder(unittest.TestCase):
    """
    Tests for converting native HTML forms into action descriptions.
    """

    def test_native_form_contract_and_choices(self) -> None:
        """
        Check that choices become enums, the time field is described and the action is disabled.
        """
        form: Dict[str, Any] = Page(DiscoverySamples.FORM).get_forms()[0]
        action: Dict[str, Any] = FormActionBuilder("https://forms.test/form", form, 0).build()
        props: Dict[str, Any] = action.get("inputSchema").get("properties")
        self.assertEqual(props.get("size").get("enum"), ["small", "large"])
        self.assertEqual(props.get("topping").get("items").get("enum"), ["cheese", "onion"])
        self.assertIn("900 seconds", props.get("delivery").get("description"))
        self.assertEqual(len(action.get("request").get("fingerprint")), 64)
        self.assertFalse(action.get("enabled"))

    def test_unsafe_or_unsupported_forms_are_not_inferred(self) -> None:
        """
        Check that hidden state, credentials, files, inline scripts and named buttons are refused.
        """
        bodies: List[str] = ['<input type="hidden" name="csrf" value="secret">', '<input type="password" name="pw">',
                             '<input type="file" name="upload">', '<input name="x" onchange="send()">',
                             '<button name="delete" value="1">Go</button>']
        body: str
        # Each body holds one control that makes the form unsafe or unsupported.
        for body in bodies:
            form: Dict[str, Any] = Page(f'<form action="/post">{body}</form>').get_forms()[0]
            with self.subTest(body=body), self.assertRaises(ValueError):
                FormActionBuilder("https://forms.test/form", form, 0).build()

    def test_a_form_that_submits_to_another_origin_is_refused(self) -> None:
        """
        Check that a form whose action is on another origin raises ValueError.
        """
        form: Dict[str, Any] = Page('<form action="https://other.test/post"><input name="q"></form>').get_forms()[0]
        with self.assertRaisesRegex(ValueError, "different origin"):
            FormActionBuilder("https://forms.test/form", form, 0).build()

    def test_optional_native_formats_allow_empty_values(self) -> None:
        """
        Check that an optional email field has no format, so it may be left blank.
        """
        html: str = ('<form action="/post"><input name="optional" type="email">'
                     '<input name="required" type="email" required></form>')
        form: Dict[str, Any] = Page(html).get_forms()[0]
        action: Dict[str, Any] = FormActionBuilder("https://forms.test/form", form, 0).build()
        props: Dict[str, Any] = action.get("inputSchema").get("properties")
        self.assertNotIn("format", props.get("optional"))
        self.assertEqual(props.get("required").get("format"), "email")

    def test_the_fingerprint_is_stable(self) -> None:
        """
        Check that two parses of the same form give the same fingerprint.
        """
        first: Dict[str, Any] = Page(DiscoverySamples.FORM).get_forms()[0]
        second: Dict[str, Any] = Page(DiscoverySamples.FORM).get_forms()[0]
        self.assertEqual(FormActionBuilder.fingerprint(first), FormActionBuilder.fingerprint(second))


if __name__ == "__main__":
    unittest.main()
