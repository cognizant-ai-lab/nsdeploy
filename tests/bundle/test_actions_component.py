import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from nsdeploy.bundle.actions_component import ActionsComponent
from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions


class TestActionsComponent(unittest.TestCase):
    """
    Tests the browser actions of a site.
    """

    def test_no_actions(self) -> None:
        """
        Check that a site without actions has no section and no files, and that the note says so.
        """
        options: BundleOptions = BundleOptions()
        self.assertIsNone(ActionsComponent.section(options))
        self.assertEqual(ActionsComponent.files(options, None), [])
        notes: List[str] = ActionsComponent.notes(options, None)
        self.assertEqual(len(notes), 1)
        self.assertIn("NONE configured", notes[0])

    def test_pages_catalog_and_adapter(self) -> None:
        """
        Check the section, the files and the notes of a site with action pages, a catalog and an adapter.
        """
        temp: str
        with tempfile.TemporaryDirectory() as temp:
            adapter: Path = Path(temp) / "custom.js"
            adapter.write_text("export function registerActions() {}\n")
            catalog: Dict[str, Any] = {"version": 1, "actions": [{"enabled": True}, {"enabled": False}]}
            options: BundleOptions = BundleOptions(actions_file=adapter, action_pages=["/booking"],
                                                   discovered_actions=catalog)
            section: Optional[Dict[str, Any]] = ActionsComponent.section(options)
            self.assertEqual(list(section), ["version", "bridge", "pages", "hostPage", "modules", "callerOrigins",
                                             "catalog", "module"])
            files: List[BundleFile] = ActionsComponent.files(options, section)
            paths: List[str] = []
            bundle_file: BundleFile
            # Collect the path of each file.
            for bundle_file in files:
                paths.append(bundle_file.get_path())
            self.assertEqual(paths, ["discovered-actions.json", "actions.js", "action-bridge.html"])
            self.assertEqual(files[1].get_content(), adapter.read_bytes())
            notes: List[str] = ActionsComponent.notes(options, section)
            self.assertTrue(notes[0].startswith("browser actions: adapter; 1 discovered operation(s); 1 form page(s)"))
            self.assertIn("remote access disabled", notes[1])

    def test_malformed_page_is_refused(self) -> None:
        """
        Check that an action page that is not origin-relative is refused.
        """
        with self.assertRaises(ValueError):
            ActionsComponent.section(BundleOptions(action_pages=["https://elsewhere.example.test/form"]))

    def test_page_warning_for_the_generated_page(self) -> None:
        """
        Check that an action page that points at the generated agent page is reported.
        """
        options: BundleOptions = BundleOptions(site_base="https://app.example.test/agents",
                                               action_pages=["/agents/", "/booking"])
        warnings: List[str] = ActionsComponent.page_warnings(options, "<div id=\"app\"></div>")
        self.assertEqual(len(warnings), 1)
        self.assertIn("--action-page /agents/ targets the generated agent page", warnings[0])
        self.assertEqual(ActionsComponent.page_warnings(options, "<form></form>"), [])
