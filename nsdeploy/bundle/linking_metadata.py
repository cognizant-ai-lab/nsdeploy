from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan


class LinkingMetadata:
    """
    Builds the public, decentralized import and export description that peer linkers read.

    The same document is written to `.well-known/nsdeploy.json` and to the `linking` section of the manifest.
    """

    @staticmethod
    def build(plan: DeploymentPlan, site_base: str, profile: HostingProfile) -> Dict[str, Any]:
        """
        Build the linking metadata of a deployed network.

        :param plan: The deployment plan.
        :param site_base: The public base URL of the site, or an empty string.
        :param profile: The hosting profile, which says where link updates are kept.
        :return: The linking metadata.
        """
        base: str = site_base.rstrip("/")
        imports: List[Dict[str, Any]] = []
        ref: str
        callers: List[str]
        # Describe each link slot and its current status.
        for ref, callers in plan.link_slots.items():
            entry: Dict[str, Any] = {
                "network": plan.network_name,
                "reference": ref,
                "callers": callers,
                "status": "linked" if plan.is_linked(ref) else "pending",
            }
            if ref in plan.links:
                entry["target"] = plan.links.get(ref)
            imports.append(entry)
        result: Dict[str, Any] = {
            "protocol": "nsdeploy-link/v1",
            "exports": [{
                "network": plan.network_name,
                "front_man": plan.front_man,
                "aliases": plan.export_aliases(),
                "url": f"{base}/{plan.network_name}" if base else plan.network_name,
            }],
            "imports": imports,
        }
        if base:
            result["site"] = base
        link_fields: Dict[str, Any] = profile.link_update_fields()
        result.update(link_fields)
        return result
