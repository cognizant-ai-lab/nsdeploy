import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict

from nsdeploy.bundle.bundle_generator import BundleGenerator
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.bundle_output import BundleOutput
from nsdeploy.bundle.manifest_builder import ManifestBuilder
from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.dependency_workspace_factory import DependencyWorkspaceFactory
from nsdeploy.generate import build_private_steward_hocon
from nsdeploy.generate import write_private_steward_manifest
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace
from nsdeploy.linker import NetworkDescription
from nsdeploy.linker import describe_config
from nsdeploy.linker import load_link_file
from nsdeploy.linker import write_link_file
from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.resolve import DEMO_MODE_MARKER
from nsdeploy.resolve import build_plan


class LinkerTests(unittest.TestCase):
    """Tests for linking dangling network references."""

    def setUp(self) -> None:
        self.temp: tempfile.TemporaryDirectory[str] = (
            tempfile.TemporaryDirectory())  # pylint: disable=consider-using-with; closed in tearDown
        self.root: Path = Path(self.temp.name)
        self.source: DependencyWorkspace = DependencyWorkspaceFactory.local(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_dangling_reference_becomes_link_slot(self) -> None:
        """Check dangling reference becomes link slot."""
        config: Dict[str, Any] = {
            "tools": [{
                "name": "travel_concierge",
                "instructions": "Arrange a trip.",
                "tools": ["airline_reservations"],
            }]
        }
        plan: DeploymentPlan = build_plan(config, "travel_agency", [], self.source)
        self.assertEqual(plan.missing_tools, [])
        self.assertEqual(plan.link_slots, {"airline_reservations": ["travel_concierge"]})

        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8091", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(deployed["tools"][0]["tools"], ["airline_reservations"])
        self.assertIn("airline_reservations", deployed["link_slots"])

    def test_configured_link_rewrites_reference_to_remote_network(self) -> None:
        """Check configured link rewrites reference to remote network."""
        config: Dict[str, Any] = {
            "links": {"airline_reservations": "http://127.0.0.1:8092/link_demo_airline"},
            "tools": [{
                "name": "travel_concierge",
                "instructions": "Arrange a trip.",
                "tools": ["airline_reservations"],
            }],
        }
        plan: DeploymentPlan = build_plan(config, "travel_agency", [], self.source)
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8091", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(
            deployed["tools"][0]["tools"],
            ["http://127.0.0.1:8092/link_demo_airline"],
        )
        self.assertEqual(deployed["link_slots"], {})

    def test_direct_url_tool_is_preserved_as_public_agent_network(self) -> None:
        """Check direct url tool is preserved as public agent network."""
        remote: str = "http://127.0.0.1:8093/seabreeze_inn"
        config: Dict[str, Any] = {
            "tools": [{
                "name": "commercial_sales_manager",
                "instructions": "Coordinate farm sales.",
                "tools": [remote],
            }],
        }
        plan: DeploymentPlan = build_plan(config, "greenbank_farm", [], self.source)

        self.assertEqual(plan.external_networks, [remote])
        self.assertEqual(plan.external_mcps, [])
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8094", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(deployed["tools"][0]["tools"], [remote])

        manifest_options: BundleOptions = BundleOptions(mock_router="http://127.0.0.1:8094/v1",
                                                        byok_router="http://127.0.0.1:8094/byok/v1",
                                                        site_base="http://127.0.0.1:8094")
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, manifest_options, ServedHostingProfile())
        self.assertIn("http://127.0.0.1:8093", manifest["allowed_peers"])
        self.assertEqual(manifest["llm_router"]["base_url"], "http://127.0.0.1:8094/byok/v1")
        self.assertFalse(manifest["llm_router"]["mock"])
        self.assertNotIn("mock_router", manifest["llm_router"])

    def test_mock_llm_is_an_explicit_developer_opt_in(self) -> None:
        """Check mock llm is an explicit developer opt in."""
        plan: DeploymentPlan = DeploymentPlan(
            network_name="demo",
            config={"tools": [{"name": "front", "instructions": "Help."}]},
            front_man="front",
        )
        options: BundleOptions = BundleOptions(mock_router="http://127.0.0.1:8091/v1",
                                               byok_router="http://127.0.0.1:8091/byok/v1",
                                               site_base="http://127.0.0.1:8091", mock_llm=True)
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(manifest["llm_router"]["base_url"], "http://127.0.0.1:8091/v1")
        self.assertEqual(manifest["llm_router"]["mock_router"], "http://127.0.0.1:8091/v1")
        self.assertTrue(manifest["llm_router"]["mock"])

    def test_mcp_url_is_not_classified_as_public_agent_network(self) -> None:
        """Check mcp url is not classified as public agent network."""
        remote: str = "https://tools.example/mcp"
        config: Dict[str, Any] = {
            "tools": [{
                "name": "front",
                "instructions": "Help.",
                "tools": [remote],
            }],
        }
        plan: DeploymentPlan = build_plan(config, "demo", [], self.source)

        self.assertEqual(plan.external_mcps, [remote])
        self.assertEqual(plan.external_networks, [])

    def test_python_coded_tools_are_ignored_with_a_warning(self) -> None:
        """Check that class and toolbox entries are ignored with a warning and dropped from the deployed network."""
        config: Dict[str, Any] = {"tools": [
            {"name": "front", "instructions": "Help.", "tools": ["private_search", "web", "call_agent", "helper"]},
            {"name": "private_search", "class": "search.Search"},
            {"name": "web", "toolbox": "web_fetch"},
            {"name": "call_agent", "toolbox": "call_agent"},
            {"name": "helper", "instructions": "Assist."},
        ]}
        logs: Any
        with self.assertLogs("nsdeploy.resolve", level="WARNING") as logs:
            plan: DeploymentPlan = build_plan(config, "portable", [], self.source)
        self.assertEqual(plan.ignored_python_tools, ["private_search", "web"])
        self.assertEqual(plan.omitted_tools, ["call_agent"])
        self.assertEqual(plan.missing_tools, [])
        self.assertEqual(len(logs.output), 2)
        self.assertIn("private_search (class search.Search)", logs.output[0])
        self.assertIn("web (toolbox web_fetch)", logs.output[1])
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8091", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual([item["name"] for item in deployed["tools"]], ["front", "helper"])
        self.assertEqual(deployed["tools"][0]["tools"], ["helper"])

    def test_unlinked_demo_leaf_remains_as_local_fallback(self) -> None:
        """Check unlinked demo leaf remains as local fallback."""
        config: Dict[str, Any] = {
            "tools": [
                {
                    "name": "travel_concierge",
                    "instructions": "Arrange a trip.",
                    "tools": ["link_demo_airline"],
                },
                {
                    "name": "link_demo_airline",
                    "instructions": DEMO_MODE_MARKER,
                    "tools": [],
                },
            ],
        }
        plan: DeploymentPlan = build_plan(config, "travel_agency", [], self.source)
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8091", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())

        self.assertEqual(plan.demo_link_fallbacks, ["link_demo_airline"])
        self.assertEqual(plan.replaced_agents, [])
        self.assertEqual([item["name"] for item in deployed["tools"]],
                         ["travel_concierge", "link_demo_airline"])
        self.assertEqual(deployed["tools"][0]["tools"], ["link_demo_airline"])

    def test_link_replaces_same_named_demo_leaf(self) -> None:
        """Check link replaces same named demo leaf."""
        config: Dict[str, Any] = {
            "links": {"link_demo_airline": "http://127.0.0.1:8092/link_demo_airline"},
            "tools": [
                {
                    "name": "travel_concierge",
                    "instructions": "Arrange a trip.",
                    "tools": ["link_demo_airline"],
                },
                {
                    "name": "link_demo_airline",
                    "instructions": DEMO_MODE_MARKER,
                    "tools": [],
                },
            ],
        }
        plan: DeploymentPlan = build_plan(config, "travel_agency", [], self.source)
        options: BundleOptions = BundleOptions(site_base="http://127.0.0.1:8091", cruse=False)
        deployed: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())

        self.assertEqual(plan.replaced_agents, ["link_demo_airline"])
        self.assertEqual([item["name"] for item in deployed["tools"]], ["travel_concierge"])
        self.assertEqual(
            deployed["tools"][0]["tools"],
            ["http://127.0.0.1:8092/link_demo_airline"],
        )

    def test_sidecar_round_trip(self) -> None:
        """Check sidecar round trip."""
        path: Path = self.root / "travel.links.json"
        expected: Dict[str, str] = {"airline_reservations": "http://127.0.0.1:8092/link_demo_airline"}
        write_link_file(path, "travel", expected)
        self.assertEqual(load_link_file(path, "travel"), expected)
        self.assertEqual(json.loads(path.read_text())["version"], 1)

    def test_callee_exports_only_its_own_identity_by_default(self) -> None:
        """Check callee exports only its own identity by default."""
        config: Dict[str, Any] = {
            "tools": [{"name": "airline_front", "instructions": "Book flights."}],
        }
        desc: NetworkDescription = describe_config(config, "link_demo_airline")
        self.assertIsInstance(desc, NetworkDescription)
        self.assertEqual(desc.aliases, ["link_demo_airline", "airline_front"])

    def test_linker_discovers_referenced_demo_leaf(self) -> None:
        """Check linker discovers referenced demo leaf."""
        config: Dict[str, Any] = {
            "tools": [
                {
                    "name": "travel_concierge",
                    "instructions": "Arrange a trip.",
                    "tools": ["link_demo_airline"],
                },
                {
                    "name": "link_demo_airline",
                    "instructions": DEMO_MODE_MARKER,
                },
            ],
        }
        desc: NetworkDescription = describe_config(config, "travel_agency")
        self.assertEqual(desc.imports, {"link_demo_airline": ["travel_concierge"]})

    def test_an_ignored_python_tool_is_dropped_and_the_site_is_not_a_peer(self) -> None:
        """Check that an ignored Python tool is dropped and the site does not list itself as a peer."""
        plan: DeploymentPlan = DeploymentPlan(
            network_name="demo", config={"tools": [{"name": "front", "instructions": "Help.", "tools": ["search"]}]},
            front_man="front", ignored_python_tools=["search"],
        )
        site: str = "http://127.0.0.1:8091"
        options: BundleOptions = BundleOptions(site_base=site, cruse=False)
        config: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, ServedHostingProfile())
        self.assertEqual(config["tools"][0]["tools"], [])
        manifest_options: BundleOptions = BundleOptions(mock_router=f"{site}/v1", byok_router=f"{site}/byok/v1",
                                                        site_base=site)
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, manifest_options, ServedHostingProfile())
        self.assertNotIn(site, manifest["allowed_peers"])
        self.assertEqual(manifest["peer_policy"]["mode"], "open")
        self.assertEqual(manifest["agent_mcp"]["endpoint"], f"{site}/mcp")
        self.assertEqual(manifest["agent_mcp"]["llm_credentials"]["mode"], "caller-byok")
        self.assertTrue(manifest["agent_mcp"]["llm_credentials"]["required"])

    def test_private_steward_is_generated_for_any_public_site(self) -> None:
        """Check private steward is generated for any public site."""
        plan: DeploymentPlan = DeploymentPlan(
            network_name="harbor_services", config={"metadata": {"description": "Harbor services"}},
            front_man="harbor_front",
            links={"harbor_guide": "http://127.0.0.1:8091/harbor_guide"},
        )
        hocon: str = build_private_steward_hocon(
            plan,
            "https://harbor.example",
            {"town_hall": "https://town-hall.example"},
        )
        self.assertIn('"class": "nsdeploy.steward.PublicAgentNetworkGateway"', hocon)
        self.assertIn('"mode": "fetch-and-run"', hocon)
        self.assertIn('"max_execution_seconds": 3600', hocon)
        self.assertIn('"mode": "open"', hocon)
        self.assertIn("https://harbor.example/mcp", hocon)
        self.assertIn("https://harbor.example/harbor_services", hocon)
        self.assertIn("http://127.0.0.1:8091/harbor_guide", hocon)
        self.assertIn("https://town-hall.example", hocon)
        self.assertIn("Never invent example domains or hostnames", hocon)
        self.assertIn("After the operator confirms an action", hocon)

    def test_generated_steward_filename_includes_network_name(self) -> None:
        """Check generated steward filename includes network name."""
        plan: DeploymentPlan = DeploymentPlan(
            network_name="harbor_services", config={"tools": [{"name": "front", "instructions": "Help."}]},
            front_man="front",
        )
        out: Path = self.root / "site"
        options: BundleOptions = BundleOptions(mock_router="http://127.0.0.1:8091/v1",
                                               byok_router="http://127.0.0.1:8091/byok/v1",
                                               site_base="http://127.0.0.1:8091", cruse=False)
        BundleGenerator.generate(plan, options, ServedHostingProfile(), out)
        self.assertTrue((out / "harbor_services_private_steward.hocon").is_file())
        self.assertFalse((out / "private-steward.hocon").exists())
        manifest: Path = out.parent / "manifest.hocon"
        self.assertTrue(manifest.is_file())
        contents: str = manifest.read_text()
        self.assertIn('"site/harbor_services_private_steward.hocon": true', contents)
        self.assertNotIn(str(manifest.parent.resolve()), contents)

    def test_static_bundle_is_self_contained_and_omits_server_features(self) -> None:
        """Check static bundle is self contained and omits server features."""
        direct_mcp: str = "https://tools.example/mcp"
        plan: DeploymentPlan = DeploymentPlan(
            network_name="portable",
            config={"tools": [{
                "name": "front", "instructions": "Help.",
                "tools": ["search", direct_mcp],
            }]},
            front_man="front",
            ignored_python_tools=["search"],
            external_mcps=[direct_mcp],
        )
        out: Path = self.root / "portable"
        runtime: Path = self.root / "runtime-source"
        runtime.mkdir()
        (runtime / "index.js").write_text("export const boot = () => {};\n")
        (runtime / "sandbox-worker.js").write_text("// worker\n")

        options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="https://api.example/v1",
                                               site_base="", cruse=False, runtime_dir=runtime)
        output: BundleOutput = BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
        manifest: Dict[str, Any] = output.get_manifest()

        config: Dict[str, Any] = json.loads((out / "portable.network.json").read_text())
        self.assertEqual(config["tools"][0]["tools"], [direct_mcp])
        self.assertEqual(config["deployment"]["omitted_python_tools"], ["search"])
        self.assertEqual(manifest["llm_router"]["base_url"], "https://api.example/v1")
        self.assertFalse(manifest["llm_router"]["mock"])
        self.assertFalse(manifest["deployment"]["browser_mock"])
        self.assertEqual(manifest["networks"][0]["front_man"], "front")
        self.assertFalse(manifest["agent_mcp"]["available"])
        self.assertEqual(manifest["linking"]["link_updates"]["mode"], "browser-local")
        self.assertTrue((out / "runtime" / "index.js").is_file())
        self.assertTrue((out / "_headers").is_file())
        self.assertTrue((out / ".htaccess").is_file())
        self.assertTrue((out / "STATIC_HOSTING.md").is_file())
        self.assertFalse((out / "portable_private_steward.hocon").exists())
        self.assertNotIn("private steward", (out / "STATIC_HOSTING.md").read_text())
        self.assertFalse((out.parent / "manifest.hocon").exists())
        index: str = (out / "index.html").read_text()
        self.assertIn('from "./runtime/index.js"', index)
        self.assertIn('href="./theme.css"', index)

        options = BundleOptions(mock_router="browser://mock", byok_router="https://api.example/v1", site_base="",
                                cruse=False, runtime_dir=runtime, mock_llm=True)
        output = BundleGenerator.generate(plan, options, StaticHostingProfile(), self.root / "portable-mock")
        mock_manifest: Dict[str, Any] = output.get_manifest()
        self.assertEqual(mock_manifest["llm_router"]["base_url"], "browser://mock")
        self.assertTrue(mock_manifest["deployment"]["browser_mock"])

    def test_static_bundle_removes_stale_private_stewards(self) -> None:
        """Check static bundle removes stale private stewards."""
        plan: DeploymentPlan = DeploymentPlan(
            network_name="portable",
            config={"tools": [{"name": "front", "instructions": "Help."}]},
            front_man="front",
        )
        out: Path = self.root / "portable"
        out.mkdir()
        (out / "portable_private_steward.hocon").write_text("stale")
        (out / "private-steward.hocon").write_text("legacy")
        (out.parent / "manifest.hocon").write_text(
            '{\n  "portable/portable_private_steward.hocon": true,\n}\n'
        )
        runtime: Path = self.root / "runtime-source"
        runtime.mkdir()
        (runtime / "index.js").write_text("export const boot = () => {};\n")
        (runtime / "sandbox-worker.js").write_text("// worker\n")

        options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="https://api.example/v1",
                                               site_base="", cruse=False, runtime_dir=runtime)
        BundleGenerator.generate(plan, options, StaticHostingProfile(), out)

        self.assertFalse((out / "portable_private_steward.hocon").exists())
        self.assertFalse((out / "private-steward.hocon").exists())
        self.assertNotIn("portable_private_steward", (out.parent / "manifest.hocon").read_text())

    def test_static_bundle_loads_the_ts_package_runtime_unless_switched_off(self) -> None:
        """
        Check that a static bundle's runtime/index.js loads the TS package runtime unless the switch is off.
        """
        plan = DeploymentPlan(
            network_name="portable", config={"tools": [{"name": "front", "instructions": "Help."}]},
            front_man="front",
        )
        runtime = self.root / "runtime-source"
        runtime.mkdir()
        (runtime / "index.js").write_text("// original\n")
        for ts_package in (True, False):
            out = self.root / f"portable-{ts_package}"
            options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="https://api.example/v1",
                                                   site_base="", cruse=False, runtime_dir=runtime,
                                                   ts_package=ts_package)
            BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
            index = (out / "runtime" / "index.js").read_text()
            if ts_package:
                self.assertEqual(index, 'export * from "./ts-package/index.js";\n')
            else:
                self.assertEqual(index, "// original\n")
        self.assertEqual((runtime / "index.js").read_text(), "// original\n")

    def test_private_steward_manifest_collects_multiple_bundles(self) -> None:
        """Check private steward manifest collects multiple bundles."""
        root: Path = self.root / "cailville"
        (root / "harbor_guide").mkdir(parents=True)
        (root / "deneman_place").mkdir(parents=True)
        (root / "harbor_guide" / "harbor_guide_private_steward.hocon").write_text("{}")
        (root / "deneman_place" / "deneman_place_private_steward.hocon").write_text("{}")
        manifest: Path = write_private_steward_manifest(root)
        contents: str = manifest.read_text()
        self.assertIn('"harbor_guide/harbor_guide_private_steward.hocon": true', contents)
        self.assertIn('"deneman_place/deneman_place_private_steward.hocon": true', contents)
        self.assertNotIn(str(root.resolve()), contents)
        self.assertLess(contents.index("deneman_place_private_steward"),
                        contents.index("harbor_guide_private_steward"))

        manifest = write_private_steward_manifest(root, active_networks=["deneman_place"])
        contents = manifest.read_text()
        self.assertIn("deneman_place_private_steward", contents)
        self.assertNotIn("harbor_guide_private_steward", contents)


if __name__ == "__main__":
    unittest.main()
