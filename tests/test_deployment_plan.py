import unittest
from typing import Any
from typing import Dict

from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.hostable_tool import HostableTool


class TestDeploymentPlan(unittest.TestCase):
    """
    Tests for the questions a deployment plan answers about its own data.
    """

    def _plan(self, config: Dict[str, Any]) -> DeploymentPlan:
        """
        Create a plan for a network whose front man is "front".

        :param config: The resolved network config.
        :return: The plan.
        """
        return DeploymentPlan(network_name="net", config=config, front_man="front")

    def test_metadata_is_empty_when_absent_or_null(self) -> None:
        """
        Check that a missing or null metadata block reads as an empty dictionary.
        """
        self.assertEqual(self._plan({}).metadata(), {})
        self.assertEqual(self._plan({"metadata": None}).metadata(), {})
        self.assertEqual(self._plan({"metadata": {"description": "d"}}).metadata(), {"description": "d"})

    def test_the_front_man_function_is_found_by_name(self) -> None:
        """
        Check that the front man's function block is returned, and an empty one when there is no front man agent.
        """
        plan: DeploymentPlan = self._plan({})
        self.assertEqual(plan.front_man_function(), {})
        plan.agents = [{"name": "helper", "function": {"description": "h"}},
                       {"name": "front", "function": {"description": "f"}}]
        self.assertEqual(plan.front_man_function(), {"description": "f"})

    def test_python_tool_names_join_hostable_and_omitted_tools(self) -> None:
        """
        Check that the names are sorted and appear once.
        """
        plan: DeploymentPlan = self._plan({})
        plan.hostable_tools = [HostableTool(name="search", class_path="a.B", module="coded_tools.a", class_name="B",
                                            description="", parameters={})]
        plan.omitted_tools = ["call_agent", "search"]
        self.assertEqual(plan.python_tool_names(), ["call_agent", "search"])

    def test_link_status_tells_linked_demo_fallback_and_pending(self) -> None:
        """
        Check the state of a linked slot, a slot with a demo fallback and an undefined slot.
        """
        plan: DeploymentPlan = self._plan({})
        plan.link_slots = {"booked": ["front"], "weather": ["front"], "maps": ["front"]}
        plan.links = {"booked": "https://booking.test/booked"}
        plan.demo_link_fallbacks = ["weather"]
        self.assertTrue(plan.is_linked("booked"))
        self.assertFalse(plan.is_linked("weather"))
        self.assertEqual(plan.link_status("booked"), DeploymentPlan.LINKED)
        self.assertEqual(plan.link_status("weather"), DeploymentPlan.DEMO_FALLBACK)
        self.assertEqual(plan.link_status("maps"), DeploymentPlan.PENDING)
        self.assertEqual(plan.pending_links(), ["weather", "maps"])

    def test_export_aliases_add_declared_aliases_once(self) -> None:
        """
        Check that string and object aliases are added after the network and front-man names, without repeats.
        """
        plan: DeploymentPlan = self._plan({"metadata": {"link_aliases": ["front", {"alias": "planner"},
                                                                         {"name": "trips"}, {}, ""]}})
        self.assertEqual(plan.export_aliases(), ["net", "front", "planner", "trips"])

    def test_export_aliases_fall_back_to_link_exports(self) -> None:
        """
        Check that link_exports is read when metadata declares no aliases, and a single string is one alias.
        """
        plan: DeploymentPlan = self._plan({"link_exports": "travel"})
        self.assertEqual(plan.export_aliases(), ["net", "front", "travel"])


if __name__ == "__main__":
    unittest.main()
