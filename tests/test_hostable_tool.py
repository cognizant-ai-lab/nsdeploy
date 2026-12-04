import unittest
from typing import Any
from typing import Dict

from nsdeploy.hostable_tool import HostableTool


class TestHostableTool(unittest.TestCase):
    """
    Tests for the tool record that the launcher serves as a local MCP server.
    """

    def test_the_host_spec_holds_what_mcp_host_reads(self) -> None:
        """
        Check that the spec carries the tool's import path, description, parameters and the given port.
        """
        parameters: Dict[str, Any] = {"type": "object", "properties": {"q": {"type": "string"}}}
        tool: HostableTool = HostableTool(name="search", class_path="ddgs_search.DdgsSearch",
                                          module="coded_tools.ddgs_search", class_name="DdgsSearch",
                                          description="Search the web.", parameters=parameters)
        self.assertEqual(tool.host_spec(8123), {
            "name": "search", "module": "coded_tools.ddgs_search", "class_name": "DdgsSearch",
            "description": "Search the web.", "parameters": parameters, "port": 8123,
        })


if __name__ == "__main__":
    unittest.main()
