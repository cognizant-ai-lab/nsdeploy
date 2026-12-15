import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from unittest.mock import MagicMock
from unittest.mock import patch

from nsdeploy.actions.action_discovery import ActionDiscovery
from nsdeploy.actions.action_lock import ActionLock
from nsdeploy.actions.form_action_builder import FormActionBuilder
from nsdeploy.actions.page import Page
from tests.actions.discovery_samples import DiscoverySamples


class TestActionLock(unittest.TestCase):
    """
    Tests for the publisher-reviewed lock file of discovered actions.
    """

    def test_lock_review_reuse_refresh_and_source_mismatch(self) -> None:
        """
        Check that the lock is written, reused without rediscovery, and refused for a changed source.
        """
        form: Dict[str, Any] = Page(DiscoverySamples.FORM).get_forms()[0]
        doc: Dict[str, Any] = {"version": 1, "source": "https://forms.test/form", "spec": None, "siteOrigin": None,
                               "actions": [FormActionBuilder("https://forms.test/form", form, 0).build()],
                               "issues": []}
        name: str = doc.get("actions")[0].get("name")
        directory: str
        scan: MagicMock
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(ActionDiscovery, "discover", return_value=doc) as scan:
            path: Path = Path(directory) / "discovered-actions.json"
            with self.assertRaisesRegex(ValueError, "No discovered actions enabled"):
                ActionLock.prepare(path, doc.get("source"))
            self.assertTrue(path.exists())
            selected: Dict[str, Any] = ActionLock.prepare(path, allow=[name])
            self.assertTrue(selected.get("actions")[0].get("enabled"))
            ActionLock.prepare(path)
            self.assertEqual(scan.call_count, 1)
            with self.assertRaisesRegex(ValueError, "source changed"):
                ActionLock.prepare(path, "https://other.test")
            with self.assertRaisesRegex(ValueError, "Unknown"):
                ActionLock.prepare(path, allow=["invented"])

    def test_initial_discovery_needs_a_site(self) -> None:
        """
        Check that a missing lock without a start URL raises ValueError.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "--action-site is required"):
                ActionLock.prepare(Path(directory) / "discovered-actions.json")

    def test_an_invalid_lock_is_refused(self) -> None:
        """
        Check that a lock with another version raises ValueError.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            path: Path = Path(directory) / "discovered-actions.json"
            path.write_text('{"version": 2, "actions": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid discovered-actions lock"):
                ActionLock.prepare(path)


if __name__ == "__main__":
    unittest.main()
