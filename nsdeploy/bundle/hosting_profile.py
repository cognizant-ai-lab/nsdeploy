from typing import Any
from typing import Dict
from typing import Optional

from nsdeploy.plan.deployment_plan import DeploymentPlan


class HostingProfile:
    """
    Answers every question on which a static bundle and a served site differ.

    A static bundle is published on any static host, without Python. A served site runs behind the nsdeploy
    launcher or service, which proxies external MCP servers, stores link updates and offers a public MCP facade.
    The bundle builders ask the profile instead of testing a static-bundle switch.
    """

    def site_path(self, relative: str) -> str:
        """
        Give the URL path by which the page reaches a file of the site.

        :param relative: The file path relative to the site directory.
        :return: The URL path of the file.
        :raises NotImplementedError: Always; an implementation knows where its files are served.
        """
        raise NotImplementedError

    def external_mcp_url(self, url: str, index: int, site_base: str) -> str:
        """
        Map the URL of an external MCP server to the URL that the deployed network calls.

        :param url: The URL of the external MCP server.
        :param index: The position of the server in the plan's list of external MCP servers.
        :param site_base: The public base URL of the site.
        :return: The URL that the deployed network calls.
        :raises NotImplementedError: Always; an implementation knows how it reaches external servers.
        """
        raise NotImplementedError

    def link_update_fields(self) -> Dict[str, Any]:
        """
        Describe where the runtime keeps the link bindings that a visitor makes.

        :return: The fields to add to the linking metadata.
        :raises NotImplementedError: Always; an implementation knows where it keeps link updates.
        """
        raise NotImplementedError

    def public_mcp_facade(self) -> bool:
        """
        Tell whether the site has a public MCP facade.

        :return: True if the site offers its network as an MCP server.
        :raises NotImplementedError: Always; an implementation knows whether it has a facade.
        """
        raise NotImplementedError

    def network_deployment(self, plan: DeploymentPlan) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the deployed network config.

        :param plan: The deployment plan.
        :return: The block, or None when the config has no such block.
        :raises NotImplementedError: Always; an implementation describes its own deployment.
        """
        raise NotImplementedError

    def manifest_deployment(self, mock_llm: bool) -> Optional[Dict[str, Any]]:
        """
        Build the `deployment` block of the manifest.

        :param mock_llm: Whether the site defaults to the mock LLM router.
        :return: The block, or None when the manifest has no such block.
        :raises NotImplementedError: Always; an implementation describes its own deployment.
        """
        raise NotImplementedError

    def boot_script(self) -> str:
        """
        Give the script element of `index.html` that boots the browser runtime.

        :return: The HTML of the script element.
        :raises NotImplementedError: Always; an implementation knows where its runtime is.
        """
        raise NotImplementedError

    def copies_runtime(self) -> bool:
        """
        Tell whether the bundle holds its own copy of the browser runtime.

        :return: True if the browser runtime is copied into the bundle.
        :raises NotImplementedError: Always; an implementation knows who serves its runtime.
        """
        raise NotImplementedError

    def writes_private_steward(self) -> bool:
        """
        Tell whether the site gets a private steward HOCON for its operator.

        :return: True if the steward HOCON is written next to the site.
        :raises NotImplementedError: Always; an implementation knows whether it has an operator side.
        """
        raise NotImplementedError

    def hosting_files(self, network_name: str, site_base: str) -> Dict[str, str]:
        """
        Build the files that configure the web host of the site.

        :param network_name: The name of the deployed network.
        :param site_base: The public base URL of the site, or an empty string.
        :return: The file texts by path relative to the site directory.
        :raises NotImplementedError: Always; an implementation knows its host.
        """
        raise NotImplementedError
