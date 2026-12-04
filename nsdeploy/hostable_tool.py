from dataclasses import dataclass
from typing import Any
from typing import Dict


@dataclass
class HostableTool:
    """
    A toolbox or coded tool that nsdeploy can run as a local MCP server.

    The resolver creates one for each tool reference it can import. A runtime port is not part of
    it: the launcher picks a free port when it starts the server, so independently launched sites
    cannot collide.
    """

    name: str
    class_path: str          # e.g. "ddgs_search.DdgsSearch" (from toolbox_info)
    module: str              # importable module, e.g. "coded_tools.ddgs_search"
    class_name: str          # e.g. "DdgsSearch"
    description: str
    parameters: Dict[str, Any]

    def host_spec(self, port: int) -> Dict[str, Any]:
        """
        Return the spec that `nsdeploy.mcp_host` reads to serve this tool.

        :param port: The private port the server listens on.
        :return: The spec, ready to write as JSON.
        """
        return {"name": self.name, "module": self.module, "class_name": self.class_name,
                "description": self.description, "parameters": self.parameters, "port": port}
