from typing import List

from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.hostable_tool import HostableTool


class DeploymentReport:
    """
    The human-readable dependency and grounding report that a build prints for a deployment plan.

    nsdeploy_service reads the tool and agent names from this text in the build log (see
    `supervisor._parse_report`), so its section headers and bullet layout are a contract.
    """

    @staticmethod
    def generate_report(plan: DeploymentPlan, static_bundle: bool = False) -> str:
        """
        Render the report.

        :param plan: The deployment plan.
        :param static_bundle: Whether the build is a static bundle, which changes how omitted tools
            and external MCP servers are explained.
        :return: The report text, one line per entry.
        """
        out: List[str] = []
        out.append(f"Network:   {plan.network_name}")
        out.append(f"Front-man: {plan.front_man}")
        out.append(f"Agents:    {len(plan.agents)}")
        out.append("")
        DeploymentReport._add_hostable_tools(out, plan)
        DeploymentReport._add_demo_mode_agents(out, plan)
        DeploymentReport._add_missing_tools(out, plan)
        DeploymentReport._add_link_slots(out, plan)
        DeploymentReport._add_omitted_tools(out, plan, static_bundle)
        DeploymentReport._add_external_mcps(out, plan, static_bundle)
        DeploymentReport._add_external_networks(out, plan)
        DeploymentReport._add_missing_includes(out, plan)
        return "\n".join(out)

    @staticmethod
    def _add_bullets(out: List[str], items: List[str]) -> None:
        """
        Add one bullet line for each item.

        :param out: The report lines. Changed in place.
        :param items: The items.
        """
        item: str
        # Each item is one bullet.
        for item in items:
            out.append(f"   • {item}")

    @staticmethod
    def _add_hostable_tools(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the hostable tools and the same-origin MCP path of each.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        out.append(f"✅ Hostable tools (will run as local MCP servers): {len(plan.hostable_tools)}")
        index: int
        tool: HostableTool
        # The launcher serves each tool under the path of its position in the plan.
        for index, tool in enumerate(plan.hostable_tools):
            out.append(f"   • {tool.name}  →  {tool.class_path}  (MCP /_mcp/{index}/mcp)")

    @staticmethod
    def _add_demo_mode_agents(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the agents that run in demo mode, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        if not plan.demo_mode_agents:
            return
        out.append("")
        out.append(f"⚠️  DEMO-MODE agents — NOT GROUNDED ({len(plan.demo_mode_agents)}): these fabricate")
        out.append("    realistic-looking answers instead of using real data/tools. Ground them later")
        out.append("    by giving each a real tool/data source and removing demo_mode from its instructions.")
        DeploymentReport._add_bullets(out, plan.demo_mode_agents)

    @staticmethod
    def _add_missing_tools(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the tool references that could not be resolved, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        if not plan.missing_tools:
            return
        out.append("")
        out.append(f"⚠️  Missing tools — NOT available in this studio checkout ({len(plan.missing_tools)}):")
        out.append("    these references are dropped from the deployed network; the agents using them")
        out.append("    will run without them. Add them to neuro-san-studio to ground these paths.")
        DeploymentReport._add_bullets(out, plan.missing_tools)

    @staticmethod
    def _add_link_slots(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the agent-network link slots and the state of each, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        if not plan.link_slots:
            return
        out.append("")
        out.append(f"🔗 Agent-network link slots ({len(plan.link_slots)}):")
        out.append("    demo leaf fallbacks remain local until linked; undefined references remain callable.")
        ref: str
        callers: List[str]
        # Each slot shows its state and the agents that call it.
        for ref, callers in plan.link_slots.items():
            state: str = plan.link_status(ref)
            status: str = "pending (link at deploy time or on first call)"
            if state == DeploymentPlan.LINKED:
                status = f"linked → {plan.links.get(ref)} (demo leaf replaced)"
            elif state == DeploymentPlan.DEMO_FALLBACK:
                status = "demo fallback active (replaceable at link time)"
            owner: str = f"; called by {', '.join(callers)}" if callers else ""
            out.append(f"   • {ref}: {status}{owner}")

    @staticmethod
    def _add_omitted_tools(out: List[str], plan: DeploymentPlan, static_bundle: bool) -> None:
        """
        Add the tools the deployment leaves out on purpose, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        :param static_bundle: Whether the build is a static bundle.
        """
        if not plan.omitted_tools:
            return
        out.append("")
        if static_bundle:
            out.append(f"ℹ️  Omitted Python/server tools ({len(plan.omitted_tools)}):")
            out.append("    static bundles do not install or execute Python tools.")
        else:
            out.append(f"ℹ️  Omitted browser-native adapters ({len(plan.omitted_tools)}):")
            out.append("    these server-side Neuro-SAN adapters are not hosted as MCP tools because")
            out.append("    the browser runtime calls peer agents directly.")
        DeploymentReport._add_bullets(out, plan.omitted_tools)

    @staticmethod
    def _add_external_mcps(out: List[str], plan: DeploymentPlan, static_bundle: bool) -> None:
        """
        Add the external MCP servers and how the site reaches them, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        :param static_bundle: Whether the build is a static bundle.
        """
        if not plan.external_mcps:
            return
        out.append("")
        if static_bundle:
            out.append(f"🔌 External MCP servers — DIRECT & callable with CORS ({len(plan.external_mcps)}):")
            out.append("    the remote server must allow browser CORS; each call still requires consent.")
        else:
            out.append(f"🔌 External MCP servers — PROXIED & callable ({len(plan.external_mcps)}): reached")
            out.append("    via a same-origin proxy (so browser CORS is a non-issue); the call still")
            out.append("    requires the remote server to be reachable + the user to consent at run time.")
        DeploymentReport._add_bullets(out, plan.external_mcps)

    @staticmethod
    def _add_external_networks(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the public agent networks the deployment calls, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        if not plan.external_networks:
            return
        out.append("")
        out.append(f"🌐 Public agent networks — callable ({len(plan.external_networks)}): loaded")
        out.append("    into the browser and run locally after the user consents to contact the site.")
        DeploymentReport._add_bullets(out, plan.external_networks)

    @staticmethod
    def _add_missing_includes(out: List[str], plan: DeploymentPlan) -> None:
        """
        Add the includes that could not be found, if any.

        :param out: The report lines. Changed in place.
        :param plan: The deployment plan.
        """
        if not plan.missing_includes:
            return
        out.append("")
        out.append(f"ℹ️  Missing includes (non-fatal, {len(plan.missing_includes)}):")
        DeploymentReport._add_bullets(out, plan.missing_includes)
