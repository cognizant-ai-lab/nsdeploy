import json
from typing import Any
from typing import Dict
from typing import Optional

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class LinksFile:
    """
    Builds `links.json`, the outbound link bindings of a site.

    The runtime adds bindings when a visitor links a pending slot. A regeneration keeps the earlier bindings that
    still name a link slot of the plan, and the plan's own links replace them. Each site owns only its own outbound
    map; the file is not a registry or a discovery service.
    """

    PATH: str = "links.json"

    @staticmethod
    def build(plan: DeploymentPlan, previous: Any) -> BundleFile:
        """
        Build `links.json` from the plan and the earlier file.

        :param plan: The deployment plan.
        :param previous: The parsed earlier `links.json`, or an empty dictionary.
        :return: The file.
        """
        previous_networks: Optional[Dict[str, Any]] = previous.get("networks")
        networks: Dict[str, Any] = previous_networks or {}
        previous_bindings: Optional[Dict[str, Any]] = networks.get(plan.network_name)
        old: Dict[str, Any] = previous_bindings or {}
        bindings: Dict[str, str] = {}
        ref: str
        url: Any
        # Keep each earlier binding of a slot that the plan still has.
        for ref, url in old.items():
            if ref in plan.link_slots and isinstance(url, str):
                bindings[ref] = url
        bindings.update(plan.links)
        document: Dict[str, Any] = {"version": 1, "networks": {plan.network_name: bindings}}
        text: str = json.dumps(document, indent=2)
        return BundleFile(LinksFile.PATH, text)
