import re
from typing import Any
from typing import Dict
from typing import List
from typing import Set

from nsdeploy.actions.action_names import ActionNames
from nsdeploy.actions.public_url import PublicUrl
from nsdeploy.actions.sensitive_names import SensitiveNames


class OpenApiActionBuilder:
    """
    Converts the operations of an OpenAPI 3 specification into disabled action descriptions.

    Only a public operation with a fixed server URL, scalar path and query parameters, and an
    optional JSON object body is converted. Each other operation is left out, and the reason is
    added to the issues list, so the publisher can see what was excluded and why.
    """

    METHODS: List[str] = ["get", "post", "put", "patch", "delete"]
    MAX_REF_DEPTH: int = 8
    SCALAR_KEYS: Set[str] = {"type", "title", "description", "enum", "minimum", "maximum", "minLength", "maxLength",
                             "format", "default", "example", "deprecated"}
    BODY_KEYS: Set[str] = {"type", "properties", "required", "additionalProperties", "description", "title"}
    FREE_FORM_KEYS: Set[str] = {"type", "additionalProperties", "description", "title"}
    EXCLUDED_PATH_RE: re.Pattern[str] = re.compile(r"/(?:admin|login|logout|register|payment)(?:/|$)", re.I)
    PATH_TEMPLATE_RE: re.Pattern[str] = re.compile(r"\{([^}]+)\}")

    @staticmethod
    def build_all(spec: Dict[str, Any], source: str, issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Convert supported OpenAPI 3 operations into disabled action descriptions.

        :param spec: The parsed OpenAPI specification.
        :param source: The source path or URL of the specification.
        :param issues: A list that receives one entry per excluded operation.
        :return: The list of action dictionaries.
        :raises ValueError: If the specification is not OpenAPI 3.
        """
        version: Any = spec.get("openapi", "")
        version_text: str = str(version)
        if not version_text.startswith("3."):
            raise ValueError("Supply an OpenAPI 3 JSON specification.")
        result: List[Dict[str, Any]] = []
        paths: Dict[str, Any] = spec.get("paths", {})
        path: str
        item: Dict[str, Any]
        action: Dict[str, Any]
        # Each path item holds one operation per HTTP method.
        for path, item in paths.items():
            method: str
            operation: Dict[str, Any]
            # Convert each operation on its own, so one bad operation excludes only itself.
            for method, operation in item.items():
                if method not in OpenApiActionBuilder.METHODS:
                    continue
                label: str = f"{method.upper()} {path}"
                try:
                    action = OpenApiActionBuilder._operation_action(spec, source, path, item, method, operation)
                    result.append(action)
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    # A malformed specification excludes the operation, not the whole build.
                    issues.append({
                        "source": source,
                        "operation": label,
                        "reason": str(exc),
                    })
        return result

    @staticmethod
    def resolve_ref(schema: Dict[str, Any], spec: Dict[str, Any], depth: int = 0) -> Dict[str, Any]:
        """
        Resolve a local OpenAPI "$ref" chain.

        :param schema: The schema that may contain a "$ref".
        :param spec: The full OpenAPI specification.
        :param depth: The current recursion depth.
        :return: The resolved schema.
        :raises ValueError: On a schema that is not an object, a non-local or unresolvable reference,
            or references nested too deeply.
        """
        if depth > OpenApiActionBuilder.MAX_REF_DEPTH:
            raise ValueError("Recursive OpenAPI references unsupported.")
        if not isinstance(schema, dict):
            raise ValueError("OpenAPI schema must be an object.")
        ref: Any = schema.get("$ref")
        if ref is None:
            return schema
        # Only a local JSON pointer, e.g. "#/components/schemas/Order", can be resolved.
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise ValueError("Only local OpenAPI references are supported.")
        value: Any = spec
        pointer: str = ref[2:]
        segments: List[str] = pointer.split("/")
        part: str
        unescaped: str
        # Follow the JSON pointer one segment at a time; "~1" is "/" and "~0" is "~".
        for part in segments:
            unescaped = part.replace("~1", "/")
            key: str = unescaped.replace("~0", "~")
            # Each pointer segment must name a key of an object.
            if not isinstance(value, dict) or key not in value:
                raise ValueError(f"Unresolvable OpenAPI reference: {ref}")
            value = value.get(key)
        return OpenApiActionBuilder.resolve_ref(value, spec, depth + 1)

    @staticmethod
    def scalar_schema(schema: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
        """
        Reduce an OpenAPI scalar schema to the supported subset.

        :param schema: The parameter or field schema.
        :param spec: The full OpenAPI specification.
        :return: The reduced schema.
        :raises ValueError: If the schema is not a supported scalar.
        """
        resolved: Dict[str, Any] = OpenApiActionBuilder.resolve_ref(schema, spec)
        unknown_keys: Set[str] = set(resolved) - OpenApiActionBuilder.SCALAR_KEYS
        # The schema must have a scalar type and use only the supported keys.
        if resolved.get("type") not in ("string", "number", "integer", "boolean") or unknown_keys:
            raise ValueError("Only scalar API parameters and explicit free-form JSON body fields are supported.")
        schema_format: Any = resolved.get("format")
        if schema_format not in (None, "email", "date", "int32", "int64", "float", "double"):
            raise ValueError("Unsupported API parameter format.")
        result: Dict[str, Any] = {}
        key: str
        value: Any
        # Keep the validation keys; drop documentation-only keys and the numeric formats.
        for key, value in resolved.items():
            if key not in ("example", "deprecated", "format"):
                result[key] = value
        if schema_format in ("email", "date"):
            result["format"] = schema_format
        return result

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments,too-many-locals
    def _operation_action(spec: Dict[str, Any], source: str, path: str, item: Dict[str, Any], method: str,
                          operation: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert one operation into an action description.

        :param spec: The parsed OpenAPI specification.
        :param source: The source path or URL of the specification.
        :param path: The path template, e.g. "/orders/{id}".
        :param item: The path item that holds the operation.
        :param method: The lowercase HTTP method.
        :param operation: The operation object.
        :return: The action dictionary.
        :raises ValueError: If the operation is not supported.
        """
        default_security: Any = spec.get("security")
        security: Any = operation.get("security", default_security)
        # Exclude an operation that needs credentials or has a sensitive or excluded path.
        if security or SensitiveNames.is_sensitive(path) or OpenApiActionBuilder.EXCLUDED_PATH_RE.search(path):
            raise ValueError("Authenticated or sensitive operation excluded.")
        endpoint: str = OpenApiActionBuilder._endpoint(spec, path, item, operation)
        props: Dict[str, Dict[str, Any]] = {}
        required: List[str] = []
        bindings: List[Dict[str, str]] = []
        OpenApiActionBuilder._add_parameters(spec, item, operation, props, required, bindings)
        request_body: Dict[str, Any] = operation.get("requestBody", {})
        body: Dict[str, Any] = OpenApiActionBuilder.resolve_ref(request_body, spec)
        json_fields: List[str] = []
        if body:
            json_fields = OpenApiActionBuilder._add_body(spec, method, body, props, required, bindings)
        OpenApiActionBuilder._check_path_parameters(endpoint, bindings)
        effect: str = "write"
        if method == "get":
            effect = "read"
        elif method == "delete":
            effect = "irreversible"
        label: str = f"{method.upper()} {path}"
        return {
            "name": ActionNames.build_names(method, endpoint),
            "description": operation.get("summary", label) + f" ({method.upper()} {endpoint})",
            "effect": effect,
            "inputSchema": {
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
            "request": {
                "kind": "http",
                "url": endpoint,
                "method": method.upper(),
                "bindings": bindings,
                "jsonFields": json_fields,
                "body": bool(body),
            },
            "evidence": {
                "source": source,
                "kind": "openapi",
            },
            "enabled": False,
        }

    @staticmethod
    def _endpoint(spec: Dict[str, Any], path: str, item: Dict[str, Any], operation: Dict[str, Any]) -> str:
        """
        Return the endpoint URL of an operation from its first server.

        :param spec: The parsed OpenAPI specification.
        :param path: The path template.
        :param item: The path item that holds the operation.
        :param operation: The operation object.
        :return: The endpoint URL, with any path template left in place.
        :raises ValueError: If the server URL is missing or templated, or the path is not a plain path.
        """
        # The operation's servers override the path item's, which override the specification's.
        spec_servers: List[Dict[str, Any]] = spec.get("servers", [])
        item_servers: List[Dict[str, Any]] = item.get("servers", spec_servers)
        servers: List[Dict[str, Any]] = operation.get("servers", item_servers)
        server_url: Any = servers[0].get("url") if servers else None
        # The endpoint needs a fixed server URL and a plain path, without a host or a query.
        if (not isinstance(server_url, str) or "{" in server_url or not path.startswith("/")
                or path.startswith("//") or "?" in path):
            raise ValueError("API requires a fixed server URL and path.")
        base_url: str = server_url.rstrip("/")
        full_url: str = base_url + path
        return PublicUrl.check(full_url)

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def _add_parameters(spec: Dict[str, Any], item: Dict[str, Any], operation: Dict[str, Any],
                        props: Dict[str, Dict[str, Any]], required: List[str], bindings: List[Dict[str, str]]) -> None:
        """
        Add the path and query parameters of an operation to its input.

        :param spec: The parsed OpenAPI specification.
        :param item: The path item, whose parameters apply to every operation on the path.
        :param operation: The operation object.
        :param props: The input property schemas, by name. Changed in place.
        :param required: The required input names. Changed in place.
        :param bindings: Where each input goes in the request. Changed in place.
        :raises ValueError: If a parameter is a header, cookie or credential, or is encoded ambiguously.
        """
        item_parameters: List[Dict[str, Any]] = item.get("parameters", [])
        operation_parameters: List[Dict[str, Any]] = operation.get("parameters", [])
        parameters: List[Dict[str, Any]] = item_parameters + operation_parameters
        parameter: Dict[str, Any]
        parameter_schema: Dict[str, Any]
        # Each parameter becomes one input property bound to the path or the query.
        for parameter in parameters:
            resolved: Dict[str, Any] = OpenApiActionBuilder.resolve_ref(parameter, spec)
            name: Any = resolved.get("name")
            if not isinstance(name, str):
                raise ValueError("API parameter has no name.")
            location: Any = resolved.get("in")
            # Only path and query parameters become inputs; headers, cookies and credentials do not.
            if location not in ("path", "query") or SensitiveNames.is_sensitive(name):
                raise ValueError("Header/cookie/credential parameters excluded.")
            style: str = resolved.get("style", "simple" if location == "path" else "form")
            # Refuse a repeated name or an encoding the runtime does not reproduce.
            if name in props or style not in ("simple", "form") or resolved.get("allowReserved"):
                raise ValueError("Ambiguous or unsupported parameter encoding.")
            parameter_schema = resolved.get("schema")
            props[name] = OpenApiActionBuilder.scalar_schema(parameter_schema, spec)
            bindings.append({"name": name, "in": location})
            # A path parameter is always required, because the URL cannot be built without it.
            if resolved.get("required") or location == "path":
                required.append(name)

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def _add_body(spec: Dict[str, Any], method: str, body: Dict[str, Any], props: Dict[str, Dict[str, Any]],
                  required: List[str], bindings: List[Dict[str, str]]) -> List[str]:
        """
        Add the fields of a JSON request body to the input of an operation.

        :param spec: The parsed OpenAPI specification.
        :param method: The lowercase HTTP method.
        :param body: The resolved request body object.
        :param props: The input property schemas, by name. Changed in place.
        :param required: The required input names. Changed in place.
        :param bindings: Where each input goes in the request. Changed in place.
        :return: The names of the fields that take JSON object text.
        :raises ValueError: If the body is not a JSON object with explicit properties, or a field conflicts
            with a parameter or is a credential.
        """
        content: Dict[str, Any] = body.get("content", {})
        # Only a non-GET operation whose body is JSON alone is supported.
        if method == "get" or set(content) != {"application/json"}:
            raise ValueError("Only JSON API request bodies are supported.")
        media: Dict[str, Any] = content.get("application/json")
        media_schema: Dict[str, Any] = media.get("schema")
        schema: Dict[str, Any] = OpenApiActionBuilder.resolve_ref(media_schema, spec)
        properties: Dict[str, Any] = schema.get("properties")
        # The body must be an object with explicit properties and only the supported keys.
        if schema.get("type") != "object" or not properties or set(schema) - OpenApiActionBuilder.BODY_KEYS:
            raise ValueError("API body needs explicit object properties.")
        json_fields: List[str] = []
        name: str
        field: Dict[str, Any]
        # Each body field becomes one input property bound to the body.
        for name, field in properties.items():
            # A body field must not reuse a parameter name or be a credential.
            if name in props or SensitiveNames.is_sensitive(name):
                raise ValueError("Conflicting or credential body field.")
            resolved: Dict[str, Any] = OpenApiActionBuilder.resolve_ref(field, spec)
            if OpenApiActionBuilder._is_free_form(resolved):
                # The agent sends a free-form object as JSON text; the runtime parses it.
                props[name] = {
                    "type": "string",
                    "maxLength": 16000,
                    "description": "JSON object text. " + resolved.get("description", ""),
                    "x-json": True,
                }
                json_fields.append(name)
            else:
                props[name] = OpenApiActionBuilder.scalar_schema(resolved, spec)
            bindings.append({"name": name, "in": "body"})
        required += schema.get("required", [])
        return json_fields

    @staticmethod
    def _is_free_form(field: Dict[str, Any]) -> bool:
        """
        Tell whether a body field is an object that accepts any properties and declares none.

        :param field: The resolved field schema.
        :return: True for a free-form JSON object field.
        """
        return (field.get("type") == "object" and field.get("additionalProperties") is True
                and not field.get("properties") and not set(field) - OpenApiActionBuilder.FREE_FORM_KEYS)

    @staticmethod
    def _check_path_parameters(endpoint: str, bindings: List[Dict[str, str]]) -> None:
        """
        Check that the path parameters are exactly the names in the endpoint template.

        :param endpoint: The endpoint URL template.
        :param bindings: Where each input goes in the request.
        :raises ValueError: If a template name has no path parameter, or a path parameter is not in the template.
        """
        found: List[str] = OpenApiActionBuilder.PATH_TEMPLATE_RE.findall(endpoint)
        template_names: Set[str] = set(found)
        path_names: Set[str] = set()
        binding: Dict[str, str]
        bound_name: str
        # Collect the names of the inputs bound to the path.
        for binding in bindings:
            if binding.get("in") == "path":
                bound_name = binding.get("name")
                path_names.add(bound_name)
        if template_names != path_names:
            raise ValueError("Path parameters do not match the endpoint template.")
