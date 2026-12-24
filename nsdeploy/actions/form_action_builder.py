import hashlib
import json
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urljoin

from nsdeploy.actions.action_names import ActionNames
from nsdeploy.actions.public_url import PublicUrl
from nsdeploy.actions.sensitive_names import SensitiveNames


class FormActionBuilder:
    """
    Converts a native HTML form, as parsed by `Page`, into a disabled action description.

    Only a form that works without JavaScript is converted: a same-origin GET or URL-encoded POST
    whose named fields are plain inputs, choices or selects. A form that needs scripts, hidden
    state, credentials or a named button is refused with a ValueError that says why.

    One instance builds one form: it collects the field schemas, the required names and the offered
    choices as it reads the form's controls.
    """

    URL_ENCODED: str = "application/x-www-form-urlencoded"
    CHOICE_KINDS: List[str] = ["radio", "checkbox"]
    REFUSED_KINDS: List[str] = ["password", "hidden", "file", "image"]
    BUTTON_KINDS: List[str] = ["submit", "button", "reset"]
    MAX_TEXT_LENGTH: int = 4096
    MAX_ITEMS: int = 100

    def __init__(self, page_url: str, form: Dict[str, Any], index: int) -> None:
        """
        Prepare the conversion of one parsed form.

        :param page_url: The URL of the page holding the form.
        :param form: The parsed form dictionary.
        :param index: The zero-based index of the form on the page.
        """
        self._page_url: str = page_url
        self._form: Dict[str, Any] = form
        self._index: int = index
        self._props: Dict[str, Dict[str, Any]] = {}
        self._required: List[str] = []
        self._options: Dict[str, List[str]] = {}

    @staticmethod
    def fingerprint(form: Dict[str, Any]) -> str:
        """
        Compute a stable SHA-256 fingerprint of a parsed form.

        :param form: The parsed form dictionary.
        :return: The hexadecimal digest.
        """
        canonical: str = json.dumps(form, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        encoded: bytes = canonical.encode()
        hashed: Any = hashlib.sha256(encoded)
        digest: str = hashed.hexdigest()
        return digest

    def build(self) -> Dict[str, Any]:
        """
        Convert this builder's parsed native form into a disabled action description.

        Call this once per instance. A second call reads the controls again into the same field schemas,
        required names and choices: it raises ValueError for a form with any non-choice field, and otherwise
        returns an equal action whose "properties" dictionary is the same object as the first action's.

        :return: The action dictionary. Its keys are the action's fields, and their values are:
            "name" (str): The readable, unique action name.
            "description" (str): What the action submits, for the agent.
            "effect" (str): Always "write", because a form submission can change state.
            "inputSchema" (Dict[str, Any]): A JSON schema of type "object". Its "properties" keys are the form
                field names, and each value is the JSON schema of that field. Its "required" value is the list
                of required field names.
            "request" (Dict[str, Any]): How the runtime submits the form, with the keys "kind" ("form"),
                "url" (the endpoint), "method" ("GET" or "POST"), "page" (the page URL), "index" (the form
                index) and "fingerprint" (the form's SHA-256 digest, to detect a changed form).
            "evidence" (Dict[str, str]): Where the action was found, with the keys "source" (the page URL)
                and "kind" ("native-form").
            "enabled" (bool): Always False; the publisher enables the action in the lock document.
        :raises ValueError: If the form uses unsupported features, or on a repeated call as described above.
        """
        submission: Dict[str, str] = self._submission()
        self._add_fields()
        if not self._props:
            raise ValueError("Form has no supported named input fields.")
        method: str = submission.get("method")
        form_url: str = self._page_url + f"?form={self._index}"
        name: str = ActionNames.build_names(method, form_url)
        seen: Dict[str, None] = dict.fromkeys(self._required)
        required: List[str] = list(seen)
        return {
            "name": name,
            "description": (f"Submit native form {self._index + 1} from {self._page_url}. "
                            "HTTP response is evidence of submission, not business acceptance."),
            "effect": "write",
            "inputSchema": {
                "type": "object",
                "properties": self._props,
                "required": required,
                "additionalProperties": False,
            },
            "request": {
                "kind": "form",
                "url": submission.get("endpoint"),
                "method": submission.get("method"),
                "page": self._page_url,
                "index": self._index,
                "fingerprint": FormActionBuilder.fingerprint(self._form),
            },
            "evidence": {
                "source": self._page_url,
                "kind": "native-form",
            },
            "enabled": False,
        }

    def _add_fields(self) -> None:
        """
        Convert the form controls, in document order, into this builder's input properties.

        :raises ValueError: If a control cannot be offered to an agent.
        """
        controls: List[Dict[str, Any]] = self._form.get("controls")
        current_select: Optional[str] = None
        control: Dict[str, Any]
        raw_kind: str
        option_text: str
        option_label: str
        choice: str
        choice_list: List[str]
        # Each named control becomes one input property; each option adds a choice to its select.
        for control in controls:
            tag: str = control.get("tag")
            control_attrs: Dict[str, str] = control.get("attributes")
            name: Optional[str] = control_attrs.get("name")
            raw_kind = control_attrs.get("type", "text")
            kind: str = raw_kind.lower()
            if tag == "option":
                # Record an option only inside a select, and skip a disabled option.
                if current_select and "disabled" not in control_attrs:
                    # An option without a value submits its text.
                    choices: List[str] = self._options.setdefault(current_select, [])
                    option_text = control.get("text")
                    option_label = option_text.strip()
                    choice = control_attrs.get("value", option_label)
                    choices.append(choice)
                continue
            if tag != "select":
                current_select = None
            FormActionBuilder._check_control(control_attrs, name, kind)
            # An unnamed or disabled control is not submitted, so it is not an input.
            if not name or "disabled" in control_attrs:
                continue
            # A named button or a readonly field submits a value the agent cannot choose.
            if tag == "button" or kind in FormActionBuilder.BUTTON_KINDS or "readonly" in control_attrs:
                raise ValueError("Named buttons or readonly fields need runtime same-origin discovery.")
            # Only radio buttons and checkboxes may share a name.
            if name in self._props and kind not in FormActionBuilder.CHOICE_KINDS:
                raise ValueError("Repeated non-choice fields are unsupported.")
            if kind in FormActionBuilder.CHOICE_KINDS:
                choice_list = self._options.setdefault(name, [])
                choice = control_attrs.get("value", "on")
                choice_list.append(choice)
            elif tag == "select":
                current_select = name
            self._props[name] = FormActionBuilder._field_schema(tag, kind, name, control_attrs)
            if "required" in control_attrs:
                self._required.append(name)
        self._add_choices()

    @staticmethod
    def _has_attribute_prefix(attrs: Dict[str, str], prefixes: List[str]) -> bool:
        """
        Tell whether any attribute name starts with one of the prefixes.

        :param attrs: The element attributes.
        :param prefixes: The name prefixes, e.g. ["on"] for inline event handlers.
        :return: True if an attribute name starts with a prefix.
        """
        key: str
        prefix_tuple: Tuple[str, ...]
        # Check each attribute name.
        for key in attrs:
            # str.startswith() takes a tuple of prefixes, not a list.
            prefix_tuple = tuple(prefixes)
            if key.startswith(prefix_tuple):
                return True
        return False

    def _submission(self) -> Dict[str, str]:
        """
        Check how the form submits.

        :return: The submission dictionary. Its keys are the submission's parts, and their values are:
            "endpoint" (str): The absolute URL the form submits to, on the page's origin.
            "method" (str): The uppercase HTTP method, "GET" or "POST".
        :raises ValueError: If the form has no native action, uses inline JavaScript, submits to another
            origin, or is not a GET or URL-encoded POST.
        """
        attrs: Dict[str, str] = self._form.get("attributes")
        action: str = attrs.get("action", "")
        # The form must submit natively, without an inline event handler.
        if not action or FormActionBuilder._has_attribute_prefix(attrs, ["on"]):
            raise ValueError("Form has no native action or uses inline JavaScript.")
        joined: str = urljoin(self._page_url, action)
        endpoint: str = PublicUrl.check(joined)
        endpoint_origin: str = PublicUrl.origin(endpoint)
        page_origin: str = PublicUrl.origin(self._page_url)
        if endpoint_origin != page_origin:
            raise ValueError("Form submits to a different origin; explicit API description needed.")
        method_text: str = attrs.get("method", "get")
        method: str = method_text.upper()
        encoding_text: str = attrs.get("enctype", FormActionBuilder.URL_ENCODED)
        encoding: str = encoding_text.lower()
        # Only a GET or a URL-encoded POST can be submitted without JavaScript.
        if method not in ("GET", "POST") or encoding != FormActionBuilder.URL_ENCODED:
            raise ValueError("Build-time forms support native GET/POST URL-encoded submissions.")
        return {
            "endpoint": endpoint,
            "method": method,
        }

    @staticmethod
    def _check_control(attrs: Dict[str, str], name: Optional[str], kind: str) -> None:
        """
        Refuse a control that needs JavaScript, carries hidden state or asks for a credential.

        :param attrs: The control attributes.
        :param name: The control name, or None.
        :param kind: The lowercase input type.
        :raises ValueError: If the control cannot be offered to an agent.
        """
        # Attributes "on*" are event handlers; attributes "form*" override the form's submission.
        scripted: bool = FormActionBuilder._has_attribute_prefix(attrs, ["on", "form"])
        sensitive: bool = bool(name) and SensitiveNames.is_sensitive(name)
        # Refuse a scripted control, a refused input type, or a credential field.
        if scripted or kind in FormActionBuilder.REFUSED_KINDS or sensitive:
            raise ValueError("Form needs JavaScript, credentials, hidden state, or unsupported controls.")

    @staticmethod
    def _field_schema(tag: str, kind: str, name: str, attrs: Dict[str, str]) -> Dict[str, Any]:
        """
        Build the JSON schema of one named form field.

        :param tag: The lowercase tag name.
        :param kind: The lowercase input type.
        :param name: The field name.
        :param attrs: The control attributes.
        :return: The field schema. Its keys are JSON schema keywords, and their values are the constraints:
            always "type" ("string", "number" or "array"), and, depending on the field, "title" (the
            aria-label or field name), "maxLength", "minimum", "maximum", "format", "description",
            "items" (the schema of each array item) and "minItems"/"maxItems" (the array size bounds).
        """
        array: Dict[str, Any] = {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": FormActionBuilder.MAX_ITEMS,
        }
        schema: Dict[str, Any] = {
            "type": "string",
            "title": attrs.get("aria-label", name),
            "maxLength": FormActionBuilder.MAX_TEXT_LENGTH,
        }
        if kind == "checkbox":
            schema = array
            if "required" in attrs:
                schema["minItems"] = 1
        elif kind == "radio":
            schema = {"type": "string"}
        elif tag == "select":
            if "multiple" in attrs:
                schema = array
        elif kind == "number":
            schema = {"type": "number"}
            html: str
            key: str
            bound_text: str
            # Copy the HTML bounds to their JSON schema names.
            for html, key in (("min", "minimum"), ("max", "maximum")):
                if html in attrs:
                    bound_text = attrs.get(html)
                    schema[key] = float(bound_text)
        elif kind in ("email", "date"):
            # An optional field may be blank, which the format would refuse.
            if "required" in attrs:
                schema["format"] = kind
            else:
                schema["description"] = (f"Optional {kind}; may be left blank. "
                                         "Validated against the source form before submission.")
        FormActionBuilder._add_hints(schema, kind, attrs)
        return schema

    @staticmethod
    def _add_hints(schema: Dict[str, Any], kind: str, attrs: Dict[str, str]) -> None:
        """
        Add the time format description and the length limit that apply to any field type.

        :param schema: The field schema. Changed in place.
        :param kind: The lowercase input type.
        :param attrs: The control attributes.
        """
        if kind == "time":
            schema["description"] = (f"Time as HH:MM; minimum {attrs.get('min', 'unspecified')}, "
                                     f"maximum {attrs.get('max', 'unspecified')}, step {attrs.get('step', '60')} "
                                     "seconds.")
        max_text: str = ""
        if "maxlength" in attrs:
            max_text = attrs.get("maxlength")
            schema["maxLength"] = int(max_text)

    def _add_choices(self) -> None:
        """
        Restrict each choice field in this builder's input properties to the values the form offers.
        """
        name: str
        values: List[str]
        schema_type: str
        seen: Dict[str, None]
        unique: List[str]
        # Each field with offered values gets an enum, on its items for a multi-value field.
        for name, values in self._options.items():
            if not values:
                continue
            schema: Dict[str, Any] = self._props.get(name)
            schema_type = schema.get("type")
            target: Dict[str, Any] = schema.get("items") if schema_type == "array" else schema
            seen = dict.fromkeys(values)
            unique = list(seen)
            target["enum"] = unique
