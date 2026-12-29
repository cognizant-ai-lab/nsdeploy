from typing import Any
from typing import Dict

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.connection.byok import BYOK_AUTH_HEADER
from nsdeploy.connection.byok import BYOK_MODEL_HEADER
from nsdeploy.plan.deployment_plan import DeploymentPlan


class AgentMcpMetadata:
    """
    Describes the machine-facing MCP facade of a deployed site.

    The same document is written to `agent-mcp.json`, to `.well-known/nsdeploy-agent.json` and to the `agent_mcp`
    section of the manifest. A static bundle has no facade, so its description says that the facade is not
    available.
    """

    @staticmethod
    def build(plan: DeploymentPlan, site_base: str, profile: HostingProfile) -> Dict[str, Any]:
        """
        Build the MCP facade description of a deployed network.

        :param plan: The deployment plan.
        :param site_base: The public base URL of the site.
        :param profile: The hosting profile, which says whether the site has a public MCP facade.
        :return: The facade description.
        """
        if not profile.public_mcp_facade():
            return {
                "protocol": "nsdeploy-agent-mcp/v1",
                "network": plan.network_name,
                "front_man": plan.front_man,
                "available": False,
                "reason": "This is a static bundle; a public MCP facade requires an application host.",
            }
        return {
            "protocol": "nsdeploy-agent-mcp/v1",
            "network": plan.network_name,
            "front_man": plan.front_man,
            "transport": "streamable-http",
            "endpoint": f"{site_base.rstrip('/')}/mcp",
            "tool": "invoke_network",
            "reachability": "open-web",
            "trust": "caller-controlled",
            "llm_credentials": {
                "mode": "caller-byok",
                "required": True,
                "transport": "http-headers",
                "authorization_header": BYOK_AUTH_HEADER,
                "model_header": BYOK_MODEL_HEADER,
                "propagation": "public-mcp-hops",
            },
            "deny_list": [],
        }
