from typing import Any
from typing import Dict
from typing import Optional

from typing_extensions import override

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class ServedHostingProfile(HostingProfile):
    """
    Describes a served site: site data that the nsdeploy launcher or service serves from the site root.

    The server provides the browser runtime, proxies external MCP servers under the site's own origin, stores link
    updates at `/_nsdeploy/links` and offers the public MCP facade. The operator gets a private steward HOCON.
    """

    @override
    def site_path(self, relative: str) -> str:
        """
        Give the URL path by which the page reaches a file of the site.

        :param relative: The file path relative to the site directory.
        :return: The path from the site root.
        """
        return f"/{relative}"

    @override
    def external_mcp_url(self, url: str, index: int, site_base: str) -> str:
        """
        Map the URL of an external MCP server to the URL that the deployed network calls.

        The same-origin proxy avoids CORS. Its URL ends in `/mcp`, so that the runtime classifies it as MCP.

        :param url: The URL of the external MCP server.
        :param index: The position of the server in the plan's list of external MCP servers.
        :param site_base: The public base URL of the site.
        :return: The URL of the server's proxy on the site.
        """
        return f"{site_base}/ext-mcp/{index}/mcp"

    @override
    def link_update_fields(self) -> Dict[str, Any]:
        """
        Describe where the runtime keeps the link bindings that a visitor makes.

        :return: The fields to add to the linking metadata.
        """
        return {"links_endpoint": "/_nsdeploy/links"}

    @override
    def public_mcp_facade(self) -> bool:
        """
        Tell whether the site has a public MCP facade.

        :return: True, because the server offers the facade.
        """
        return True

    @override
    def network_deployment(self, plan: DeploymentPlan) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the deployed network config.

        :param plan: The deployment plan.
        :return: None, because a served config has no such block.
        """
        return None

    @override
    def manifest_deployment(self, mock_llm: bool) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the manifest.

        :param mock_llm: Whether the site defaults to the mock LLM router.
        :return: None, because a served manifest has no such block.
        """
        return None

    @override
    def boot_script(self) -> str:
        """
        Give the script element of `index.html` that boots the browser runtime.

        :return: The HTML of the script element, which loads the runtime and `site.js` from the site root.
        """
        return """\
<script type="module">
    import { boot } from "/runtime/index.js";
    boot("#app").then(async (runtime) => {
      try {
        const site = await import("/site.js");
        await site.customize?.({ root: document.querySelector("#app"), runtime });
      } catch (e) {
        console.error("Site customization error", e);
      }
    }).catch((e) => {
      const a = document.querySelector("#app"); if (a) a.textContent = "Boot error: " + e.message;
      console.error(e);
    });
  </script>\
"""

    @override
    def copies_runtime(self) -> bool:
        """
        Tell whether the bundle holds its own copy of the browser runtime.

        :return: False, because the server serves the runtime.
        """
        return False

    @override
    def writes_private_steward(self) -> bool:
        """
        Tell whether the site gets a private steward HOCON for its operator.

        :return: True.
        """
        return True

    @override
    def hosting_files(self, network_name: str, site_base: str) -> Dict[str, str]:
        """
        Build the files that configure the web host of the site.

        :param network_name: The name of the deployed network.
        :param site_base: The public base URL of the site, or an empty string.
        :return: No files, because the server sets its own headers.
        """
        return {}
