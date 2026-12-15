import copy
from typing import Any
from typing import Dict
from typing import List
from typing import Set

from nsdeploy.bundle.branding import Branding
from nsdeploy.bundle.cruse_directive import CruseDirective
from nsdeploy.deployment_plan import DeploymentPlan


class NetworkConfigBuilder:
    """
    Builds the deployed network config, `<network>.network.json`.

    The deployed config keeps only LLM agents. External MCP server references are mapped to MCP-proxy URLs on a
    served site and kept as they are in a static bundle; public agent-network URLs are kept; missing, omitted and
    ignored Python tool references are dropped.
    """

    @staticmethod
    # pylint: disable-next=too-many-branches,too-many-locals
    def build(plan: DeploymentPlan, site_base: str, cruse: bool = True,
              static_bundle: bool = False) -> Dict[str, Any]:
        """
        Build the deployed network config from a deployment plan.

        :param plan: The deployment plan.
        :param site_base: The public base URL of the site.
        :param cruse: Whether to append the CRUSE directive to every agent's instructions.
        :param static_bundle: Whether the output is a static bundle without Python services.
        :return: The deployed network config.
        """
        # A served site reaches external MCP servers through a same-origin proxy, which avoids CORS, under a
        # clean /mcp URL so that the runtime classifies them as MCP.
        ext_url: Dict[str, str] = {}
        index: int
        url: str
        # Map each external MCP URL to its deployed URL.
        for index, url in enumerate(plan.external_mcps):
            ext_url[url] = url if static_bundle else f"{site_base}/ext-mcp/{index}/mcp"
        drop: Set[str] = set(plan.missing_tools)
        drop.update(plan.omitted_tools)
        drop.update(plan.ignored_python_tools)

        config: Dict[str, Any] = copy.deepcopy(plan.config)
        NetworkConfigBuilder.seed_default_model(config)
        if cruse:
            config["cruse"] = {"version": 1}
        new_tools: List[Dict[str, Any]] = []
        entry: Dict[str, Any]
        # Keep only LLM agents; the leaf coded and toolbox entries are not deployed.
        for entry in config.get("tools", []) or []:
            if not ("instructions" in entry and "class" not in entry and "toolbox" not in entry):
                continue
            if entry.get("name") in plan.replaced_agents:
                continue
            agent: Dict[str, Any] = copy.deepcopy(entry)
            mapped: List[str] = []
            ref: str
            # Map each tool reference of the agent to its deployed form.
            for ref in agent.get("tools", []) or []:
                if ref in ext_url:
                    mapped.append(ext_url.get(ref))
                elif ref in plan.links:
                    mapped.append(plan.links.get(ref))
                elif ref in drop:
                    continue  # missing, omitted or ignored Python tool
                else:
                    mapped.append(ref)  # sub-agent or unresolved link-slot reference
            if "tools" in agent:
                agent["tools"] = mapped
            if cruse:  # augment instructions so the agent emits generative-UI widgets
                instructions: str = (agent.get("instructions", "") or "").rstrip()
                agent["instructions"] = instructions + "\n\n" + CruseDirective.build()
            new_tools.append(agent)
        config["tools"] = new_tools
        link_slots: Dict[str, Any] = {}
        # Describe each pending link slot with its callers.
        for ref in plan.pending_links():
            link_slots[ref] = {"callers": plan.link_slots.get(ref)}
        config["link_slots"] = link_slots
        # Keep the developer-facing reference for the pre-consent UI. The peer manifest cannot be fetched until
        # after consent, so the URL alone does not name a linked network at prompt time.
        link_labels: Dict[str, str] = {}
        target: str
        # Label each linked URL with its brandized reference.
        for ref, target in plan.links.items():
            link_labels[target] = Branding.brandize(ref)
        config["link_labels"] = link_labels
        if static_bundle:
            omitted_tools: List[str] = plan.python_tool_names()
            config["deployment"] = {
                "mode": "static",
                "omitted_python_tools": omitted_tools,
                "external_mcp_transport": "direct-cors",
                "link_persistence": "browser-local",
            }
        return config

    @staticmethod
    def seed_default_model(config: Dict[str, Any]) -> None:
        """
        Give the config a top-level `llm_config.model_name` when it lists only `fallbacks`.

        neuro-san tries the fallbacks in order. The browser runtime and the MCP facade read a single `model_name`
        and otherwise default to the mock model, which a real BYOK upstream rejects.

        :param config: The network config, changed in place.
        """
        llm: Any = config.get("llm_config")
        if not isinstance(llm, dict) or llm.get("model_name"):
            return
        fallback: Any
        # Take the model of the first fallback that names one.
        for fallback in llm.get("fallbacks") or []:
            if isinstance(fallback, dict) and fallback.get("model_name"):
                llm["model_name"] = fallback.get("model_name")
                return
