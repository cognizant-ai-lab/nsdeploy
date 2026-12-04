from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import ClassVar
from typing import Dict
from typing import List
from typing import Set

from nsdeploy.hostable_tool import HostableTool


@dataclass
class DeploymentPlan:  # pylint: disable=too-many-instance-attributes
    """
    The flat, dependency-checked deployment plan for one agent network.

    The resolver fills it (see `resolve.build_plan`). Site generation, the launcher, theming and
    commerce read it. Its methods answer questions about the plan's own data, so each reader
    gets the same answer.
    """

    LINKED: ClassVar[str] = "linked"
    DEMO_FALLBACK: ClassVar[str] = "demo-fallback"
    PENDING: ClassVar[str] = "pending"

    network_name: str
    config: Dict[str, Any]               # fully-resolved network config
    front_man: str
    agents: List[Dict[str, Any]] = field(default_factory=list)
    demo_mode_agents: List[str] = field(default_factory=list)
    hostable_tools: List[HostableTool] = field(default_factory=list)
    missing_tools: List[str] = field(default_factory=list)       # referenced, unresolvable
    external_mcps: List[str] = field(default_factory=list)       # http(s) MCP URLs — proxied & callable
    external_networks: List[str] = field(default_factory=list)   # public agent-network URLs
    missing_includes: List[str] = field(default_factory=list)
    omitted_tools: List[str] = field(default_factory=list)      # recognized but not needed/hostable here
    link_slots: Dict[str, List[str]] = field(default_factory=dict)  # dangling agent ref -> callers
    links: Dict[str, str] = field(default_factory=dict)         # dangling ref -> remote network URL
    demo_link_fallbacks: List[str] = field(default_factory=list)  # local demo leaves usable until linked
    replaced_agents: List[str] = field(default_factory=list)    # demo leaves removed in favor of links
    notes: List[str] = field(default_factory=list)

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
        Return the names of the tools that need a Python process: the hostable and the omitted tools.

        A static bundle has no Python process, so it leaves all of these out.

        :return: The tool names, sorted.
        """
        names: Set[str] = set(self.omitted_tools)
        tool: HostableTool
        # Every hostable tool runs as a Python MCP server.
        for tool in self.hostable_tools:
            names.add(tool.name)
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
        configured: Any = self.metadata().get("link_aliases", []) or self.config.get("link_exports", []) or []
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
