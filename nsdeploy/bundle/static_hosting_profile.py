from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from typing_extensions import override

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.static_hosting_files import StaticHostingFiles
from nsdeploy.plan.deployment_plan import DeploymentPlan


class StaticHostingProfile(HostingProfile):
    """
    Describes a static bundle: a directory that any static web host can publish, without Python.

    The page loads every file relative to itself, so the bundle can be published under any path. The bundle holds
    its own browser runtime, calls external MCP servers directly (they must allow CORS) and keeps link updates in
    the browser. It has no public MCP facade and no operator side.
    """

    @override
    def site_path(self, relative: str) -> str:
        """
        Give the URL path by which the page reaches a file of the site.

        :param relative: The file path relative to the site directory.
        :return: The path relative to the page.
        """
        return f"./{relative}"

    @override
    def external_mcp_url(self, url: str, index: int, site_base: str) -> str:
        """
        Map the URL of an external MCP server to the URL that the deployed network calls.

        :param url: The URL of the external MCP server.
        :param index: The position of the server in the plan's list of external MCP servers.
        :param site_base: The public base URL of the site.
        :return: The URL itself, because the browser calls the server directly.
        """
        return url

    @override
    def link_update_fields(self) -> Dict[str, Any]:
        """
        Describe where the runtime keeps the link bindings that a visitor makes.

        :return: The fields to add to the linking metadata.
        """
        return {"link_updates": {"mode": "browser-local"}}

    @override
    def public_mcp_facade(self) -> bool:
        """
        Tell whether the site has a public MCP facade.

        :return: False, because a facade needs an application host.
        """
        return False

    @override
    def network_deployment(self, plan: DeploymentPlan) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the deployed network config.

        :param plan: The deployment plan.
        :return: The block, which names the Python tools that the bundle leaves out.
        """
        omitted_tools: List[str] = plan.python_tool_names()
        return {
            "mode": "static",
            "omitted_python_tools": omitted_tools,
            "external_mcp_transport": "direct-cors",
            "link_persistence": "browser-local",
        }

    @override
    def manifest_deployment(self, mock_llm: bool) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the manifest.

        :param mock_llm: Whether the site defaults to the mock LLM router.
        :return: The block.
        """
        return {
            "mode": "static",
            "self_contained_runtime": True,
            "browser_mock": mock_llm,
            "direct_byok": True,
            "direct_mcp_requires_cors": True,
            "public_mcp_facade": False,
        }

    @override
    def boot_script(self) -> str:
        """
        Give the script element of `index.html` that boots the browser runtime.

        :return: The HTML of the script element, which loads the runtime and `site.js` relative to the page.
        """
        return """\
<script type="module">
    import { boot } from "./runtime/index.js";
    const siteBase = new URL("./", window.location.href).href;
    boot("#app", {
      originUrl: siteBase,
      sandboxWorkerUrl: new URL("runtime/sandbox-worker.js", siteBase).href,
    }).then(async (runtime) => {
      try {
        const site = await import("./site.js");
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

        :return: True, because a static host has no launcher to serve it.
        """
        return True

    @override
    def writes_private_steward(self) -> bool:
        """
        Tell whether the site gets a private steward HOCON for its operator.

        :return: False, because the steward is not a browser asset.
        """
        return False

    @override
    def hosting_files(self, network_name: str, site_base: str) -> Dict[str, str]:
        """
        Build the files that configure the web host of the site.

        :param network_name: The name of the deployed network.
        :param site_base: The public base URL of the site, or an empty string.
        :return: `_headers`, `.htaccess` and `STATIC_HOSTING.md` by path relative to the site directory.
        """
        return StaticHostingFiles.build(network_name, site_base)
