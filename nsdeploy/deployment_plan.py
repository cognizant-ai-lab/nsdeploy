from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set


class DeploymentPlan:  # pylint: disable=too-many-instance-attributes
    """
    The flat, dependency-checked deployment plan for one agent network.

    The resolver fills it (see `resolve.build_plan`). Site generation, the launcher, theming and
    commerce read it. Its methods answer questions about the plan's own data, so each reader
    gets the same answer.
    """

    LINKED: str = "linked"
    DEMO_FALLBACK: str = "demo-fallback"
    PENDING: str = "pending"

    # pylint: disable-next=too-many-arguments,too-many-locals
    def __init__(self, network_name: str, config: Dict[str, Any], front_man: str, *,
                 agents: Optional[List[Dict[str, Any]]] = None,
                 demo_mode_agents: Optional[List[str]] = None,
                 ignored_python_tools: Optional[List[str]] = None,
                 missing_tools: Optional[List[str]] = None,
                 external_mcps: Optional[List[str]] = None,
                 external_networks: Optional[List[str]] = None,
                 missing_includes: Optional[List[str]] = None,
                 omitted_tools: Optional[List[str]] = None,
                 link_slots: Optional[Dict[str, List[str]]] = None,
                 links: Optional[Dict[str, str]] = None,
                 demo_link_fallbacks: Optional[List[str]] = None,
                 replaced_agents: Optional[List[str]] = None,
                 notes: Optional[List[str]] = None) -> None:
        """
        Create a plan. Each collection not given starts empty.

        :param network_name: The name of the agent network.
        :param config: The fully resolved network config.
        :param front_man: The name of the agent that receives the user's requests.
        :param agents: The agent specs of the network.
        :param demo_mode_agents: The agents that fabricate answers because they have no real tools.
        :param ignored_python_tools: The Python coded tools (class and toolbox entries), which nsdeploy does
            not run and drops from the deployed network.
        :param missing_tools: The tools that are referenced but cannot be resolved.
        :param external_mcps: The http(s) MCP server URLs, which are proxied and callable.
        :param external_networks: The URLs of public agent networks.
        :param missing_includes: The included files that could not be found.
        :param omitted_tools: The server-side adapters that the browser runtime does not need.
        :param link_slots: The callers of each dangling agent reference.
        :param links: The remote network URL bound to each dangling reference.
        :param demo_link_fallbacks: The local demo leaves that answer until their slot is linked.
        :param replaced_agents: The demo leaves removed in favor of links.
        :param notes: Free-form notes about the plan.
        """
        self.network_name: str = network_name
        self.config: Dict[str, Any] = config
        self.front_man: str = front_man
        self.agents: List[Dict[str, Any]] = agents if agents is not None else []
        self.demo_mode_agents: List[str] = demo_mode_agents if demo_mode_agents is not None else []
        self.ignored_python_tools: List[str] = ignored_python_tools if ignored_python_tools is not None else []
        self.missing_tools: List[str] = missing_tools if missing_tools is not None else []
        self.external_mcps: List[str] = external_mcps if external_mcps is not None else []
        self.external_networks: List[str] = external_networks if external_networks is not None else []
        self.missing_includes: List[str] = missing_includes if missing_includes is not None else []
        self.omitted_tools: List[str] = omitted_tools if omitted_tools is not None else []
        self.link_slots: Dict[str, List[str]] = link_slots if link_slots is not None else {}
        self.links: Dict[str, str] = links if links is not None else {}
        self.demo_link_fallbacks: List[str] = demo_link_fallbacks if demo_link_fallbacks is not None else []
        self.replaced_agents: List[str] = replaced_agents if replaced_agents is not None else []
        self.notes: List[str] = notes if notes is not None else []

    def metadata(self) -> Dict[str, Any]:
        """
        Return the network's "metadata" block.

        :return: The metadata, or an empty dictionary when the network has none.
        """
        return self.config.get("metadata", {}) or {}

    def front_man_function(self) -> Dict[str, Any]:
        """
        Return the "function" block of the front man, which describes the network to its callers.

        :return: The front man's function block, or an empty dictionary when there is no front man agent.
        """
        agent: Dict[str, Any]
        # The first agent with the front man's name is the front man.
        for agent in self.agents:
            if agent.get("name") == self.front_man:
                return agent.get("function", {})
        return {}

    def python_tool_names(self) -> List[str]:
        """
        Return the names of the Python tools that the deployed network leaves out.

        They are the ignored Python coded tools and the omitted server-side adapters.

        :return: The tool names, sorted.
        """
        names: Set[str] = set(self.omitted_tools)
        name: str
        # Add each ignored coded tool to the omitted adapters.
        for name in self.ignored_python_tools:
            names.add(name)
        return sorted(names)

    def is_linked(self, ref: str) -> bool:
        """
        Tell whether a link slot is bound to a remote agent network.

        :param ref: The agent reference that names the slot.
        :return: True if the plan holds a link for the reference.
        """
        return ref in self.links

    def link_status(self, ref: str) -> str:
        """
        Return the state of a link slot.

        :param ref: The agent reference that names the slot.
        :return: LINKED if the slot is bound to a remote network, DEMO_FALLBACK if a local demo leaf
            answers until it is linked, else PENDING.
        """
        if self.is_linked(ref):
            return self.LINKED
        if ref in self.demo_link_fallbacks:
            return self.DEMO_FALLBACK
        return self.PENDING

    def pending_links(self) -> List[str]:
        """
        Return the link slots that are not bound to a remote network yet.

        :return: The slot references, in link-slot order.
        """
        pending: List[str] = []
        ref: str
        # Keep each slot that has no link.
        for ref in self.link_slots:
            if not self.is_linked(ref):
                pending.append(ref)
        return pending

    def export_aliases(self) -> List[str]:
        """
        Return the names under which a peer network can link to this network.

        They are the network name, the front man, and the aliases the network declares in
        metadata.link_aliases or, failing that, link_exports. An alias is a string or an object
        with an "alias" or "name" key.

        :return: The aliases, without empty or repeated names, in that order.
        """
        candidates: List[Any] = [self.network_name, self.front_man]
        metadata: Dict[str, Any] = self.metadata()
        configured: Any = metadata.get("link_aliases", []) or self.config.get("link_exports", []) or []
        if isinstance(configured, str):
            configured = [configured]
        item: Any
        # Take each declared alias from its string or object form.
        for item in configured:
            alias: Any = item
            if not isinstance(item, str):
                entry: Dict[str, Any] = item or {}
                alias = entry.get("alias") or entry.get("name")
            if alias:
                candidates.append(alias)
        aliases: List[str] = []
        candidate: Any
        # Keep the first occurrence of each name.
        for candidate in candidates:
            if candidate and candidate not in aliases:
                aliases.append(candidate)
        return aliases
