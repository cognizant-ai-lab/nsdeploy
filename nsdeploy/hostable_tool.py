from typing import Any
from typing import Dict


class HostableTool:
    """
    A toolbox or coded tool that nsdeploy can run as a local MCP server.

    The resolver creates one for each tool reference it can import. A runtime port is not part of
    it: the launcher picks a free port when it starts the server, so independently launched sites
    cannot collide.
    """

    # pylint: disable-next=too-many-arguments
    def __init__(self, *, name: str, class_path: str, module: str, class_name: str, description: str,
                 parameters: Dict[str, Any]) -> None:
        """
        Create the record of one hostable tool.

        :param name: The tool name that agents use.
        :param class_path: The class path from toolbox_info, for example "ddgs_search.DdgsSearch".
        :param module: The importable module, for example "coded_tools.ddgs_search".
        :param class_name: The class name in the module, for example "DdgsSearch".
        :param description: The tool description for its callers.
        :param parameters: The JSON schema of the tool's parameters.
        """
        self.name: str = name
        self.class_path: str = class_path
        self.module: str = module
        self.class_name: str = class_name
        self.description: str = description
        self.parameters: Dict[str, Any] = parameters

    def host_spec(self, port: int) -> Dict[str, Any]:
        """
        Return the spec that `nsdeploy.mcp_host` reads to serve this tool.

        :param port: The private port the server listens on.
        :return: The spec, ready to write as JSON.
        """
        return {"name": self.name,
                "module": self.module,
                "class_name": self.class_name,
                "description": self.description,
                "parameters": self.parameters,
                "port": port}
