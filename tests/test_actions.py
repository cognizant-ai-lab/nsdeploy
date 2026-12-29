import json
from pathlib import Path
import tempfile
from typing import Any
from typing import Dict
from typing import List
import unittest

from nsdeploy.bundle.bundle_generator import BundleGenerator
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.bundle_output import BundleOutput
from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.served_hosting_profile import ServedHostingProfile
from nsdeploy.bundle.static_hosting_profile import StaticHostingProfile
from nsdeploy.plan.deployment_plan import DeploymentPlan
from nsdeploy.bundle.form_actions import action_discovery_config


class ActionBundleTests(unittest.TestCase):
    """Tests for generated site action bundles and discovery configuration."""

    def test_discovery_has_no_guessed_route_and_host_forms_are_explicit(self) -> None:
        """Check discovery has no guessed route and host forms are explicit."""
        self.assertEqual(action_discovery_config(), {})
        config: Dict[str, Any] = action_discovery_config(host_page=True)
        self.assertTrue(config["hostPage"])
        self.assertEqual(config["pages"], [])
        with self.assertRaises(ValueError):
            action_discovery_config(host_page=True, callers=["https://caller.test"])

    def test_subpath_headers_only_expose_public_agent_data(self) -> None:
        """Check subpath headers only expose public agent data."""
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            out: Path = Path(directory)
            config: Dict[str, Any] = {"tools": [{"name": "front", "instructions": "Help."}]}
            plan: DeploymentPlan = DeploymentPlan(network_name="example", config=config, front_man="front")
            options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="",
                                                   site_base="https://app.test/agents/example")
            output: BundleOutput = BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
            manifest: Dict[str, Any] = output.get_manifest()
            self.assertNotIn("actions", manifest)
            self.assertIn("NONE configured", "\n".join(output.get_notes()))
            headers: str = (out / "_headers").read_text()
            self.assertIn("/agents/example/example.network.json\n  Access-Control-Allow-Origin: *", headers)
            self.assertIn("/agents/example/runtime/sandbox-worker.js\n  Content-Security-Policy:", headers)
            self.assertNotIn("/*", headers)
            self.assertNotIn("actions.js", headers)
            self.assertNotIn("action-bridge.html", headers)
            self.assertIn("<FilesMatch", (out / ".htaccess").read_text())
            options = BundleOptions(mock_router="browser://mock", byok_router="",
                                    site_base="https://app.test/agents/example", action_pages=["/agents/example/"])
            output = BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
            self.assertIn("targets the generated agent page, which has no native forms", "\n".join(output.get_notes()))

    def test_native_forms_need_no_adapter_and_remain_static(self) -> None:
        """Check native forms need no adapter and remain static."""
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            config: Dict[str, Any] = {"tools": [{"name": "front", "instructions": "Help."}]}
            plan: DeploymentPlan = DeploymentPlan(network_name="example", config=config, front_man="front")
            out: Path = Path(directory)
            options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="", site_base="",
                                                   action_pages=["/booking"], action_modules=["/js/cart.js"],
                                                   action_caller_origins=["https://caller.example"])
            output: BundleOutput = BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
            manifest: Dict[str, Any] = output.get_manifest()
            self.assertEqual(manifest["actions"]["pages"], ["/booking"])
            self.assertNotIn("module", manifest["actions"])
            self.assertFalse((out / "actions.js").exists())
            self.assertTrue((out / "action-bridge.html").exists())
            self.assertTrue((out / "runtime/form-actions.js").exists())

    def test_discovery_configuration_rejects_foreign_pages_and_inexact_callers(self) -> None:
        """Check discovery configuration rejects foreign pages and inexact callers."""
        paths: List[str] = ["https://elsewhere.test/form", "//elsewhere.test/form", "/\\elsewhere.test/form", "form",
                            "/form#x"]
        path: str
        for path in paths:
            with self.assertRaises(ValueError):
                action_discovery_config([path])
        caller: str
        for caller in ["*", "https://caller.test/path", "https://caller.test/", "https://user:password@caller.test"]:
            with self.assertRaises(ValueError):
                action_discovery_config(["/form"], callers=[caller])

    def test_adapter_and_bridge_are_published_without_hocon_changes(self) -> None:
        """Check adapter and bridge are published without hocon changes."""
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            root: Path = Path(directory)
            source: Path = root / "source"
            source.mkdir()
            adapter: Path = source / "actions.js"
            adapter.write_text("export function registerActions(actions) {}\n")
            original: Dict[str, Any] = {"tools": [{"name": "front", "instructions": "Help.", "tools": []}]}
            plan: DeploymentPlan = DeploymentPlan(network_name="example", config=original, front_man="front")
            static: bool
            for static in (False, True):
                out: Path = root / str(static)
                options: BundleOptions = BundleOptions(mock_router="browser://mock",
                                                       byok_router="https://model.test/v1", site_base="",
                                                       site_source_dir=source)
                profile: HostingProfile = StaticHostingProfile() if static else ServedHostingProfile()
                output: BundleOutput = BundleGenerator.generate(plan, options, profile, out)
                manifest: Dict[str, Any] = output.get_manifest()
                self.assertEqual(manifest["actions"]["module"], "./actions.js")
                self.assertEqual((out / "actions.js").read_text(), adapter.read_text())
                self.assertIn("./runtime/action-bridge.js", (out / "action-bridge.html").read_text())
                config: Dict[str, Any] = json.loads((out / "example.network.json").read_text())
                self.assertEqual(config["tools"][0]["tools"], [])
                self.assertEqual(plan.config, original)
                # No adapter on regeneration means no discovery or execution,
                # even if stale static files remain on the host.
                options = BundleOptions(mock_router="browser://mock", byok_router="https://model.test/v1",
                                        site_base="")
                output = BundleGenerator.generate(plan, options, profile, out)
                manifest = output.get_manifest()
                self.assertNotIn("actions", manifest)

    def test_explicit_adapter_overrides_site_convention(self) -> None:
        """Check explicit adapter overrides site convention."""
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            root: Path = Path(directory)
            adapter: Path = root / "custom.js"
            adapter.write_text("export function registerActions() {}")
            config: Dict[str, Any] = {"tools": [{"name": "front", "instructions": "Help."}]}
            plan: DeploymentPlan = DeploymentPlan(network_name="example", config=config, front_man="front")
            options: BundleOptions = BundleOptions(mock_router="browser://mock", byok_router="", site_base="",
                                                   actions_file=adapter)
            output: BundleOutput = BundleGenerator.generate(plan, options, ServedHostingProfile(), root / "out")
            manifest: Dict[str, Any] = output.get_manifest()
            self.assertEqual(manifest["actions"]["version"], 1)
            self.assertEqual((root / "out/actions.js").read_text(), adapter.read_text())

    def test_static_catalog_is_loaded_without_adapter_and_not_exposed_by_cors(self) -> None:
        """Check static catalog is loaded without adapter and not exposed by cors."""
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            out: Path = Path(directory)
            config: Dict[str, Any] = {'tools': [{'name': 'front', 'instructions': 'Help.'}]}
            plan: DeploymentPlan = DeploymentPlan(network_name='test', config=config, front_man='front')
            options: BundleOptions = BundleOptions(mock_router='browser://mock', byok_router='',
                                                   site_base='https://agent.test/test',
                                                   discovered_actions={'version': 1, 'actions': []},
                                                   action_caller_origins=['https://caller.test'])
            output: BundleOutput = BundleGenerator.generate(plan, options, StaticHostingProfile(), out)
            manifest: Dict[str, Any] = output.get_manifest()
            self.assertEqual(manifest['actions']['catalog'], './discovered-actions.json')
            self.assertTrue((out / 'runtime/discovered-actions.js').exists())
            self.assertFalse((out / 'actions.js').exists())
            self.assertNotIn('discovered-actions', (out / '_headers').read_text())
