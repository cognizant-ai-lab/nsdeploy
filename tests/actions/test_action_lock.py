import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict

from nsdeploy.actions.action_lock import ActionLock
from nsdeploy.actions.form_action_builder import FormActionBuilder
from nsdeploy.actions.page import Page
from tests.actions.discovery_samples import DiscoverySamples


class TestActionLock(unittest.TestCase):
    """
    Tests for the publisher-reviewed lock file of discovered actions.
    """

    SOURCE: str = "https://forms.test/form"

    @staticmethod
    def _doc() -> Dict[str, Any]:
        """
        Build a lock document with one disabled form action.

        :return: The lock document.
        """
        form: Dict[str, Any] = Page(DiscoverySamples.FORM).get_forms()[0]
        return {"version": 1, "source": TestActionLock.SOURCE, "spec": None, "siteOrigin": None,
                "actions": [FormActionBuilder(TestActionLock.SOURCE, form, 0).build()], "issues": []}

    def test_review_writes_the_lock_and_needs_an_enabled_action(self) -> None:
        """
        Check that review writes the lock, refuses no enabled action, and enables an allowed name.
        """
        doc: Dict[str, Any] = self._doc()
        name: str = doc.get("actions")[0].get("name")
        directory: str
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            path: Path = Path(directory) / "discovered-actions.json"
            lock: ActionLock = ActionLock(path, self.SOURCE)
            lock.record(doc)
            with self.assertRaisesRegex(ValueError, "No discovered actions enabled"):
                lock.review(False, ())
            self.assertTrue(path.exists())
            selected: Dict[str, Any] = lock.review(False, [name])
            self.assertTrue(selected.get("actions")[0].get("enabled"))
            written: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(written.get("actions")[0].get("enabled"))

    def test_an_unknown_allowed_name_is_refused(self) -> None:
        """
        Check that a name in allow that matches no action raises ValueError.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            lock: ActionLock = ActionLock(Path(directory) / "discovered-actions.json")
            lock.record(self._doc())
            with self.assertRaisesRegex(ValueError, "Unknown"):
                lock.review(False, ["invented"])

    def test_load_checks_the_sources(self) -> None:
        """
        Check that a lock loads for no or the same source and is refused for a changed source.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            path: Path = Path(directory) / "discovered-actions.json"
            path.write_text(json.dumps(self._doc()), encoding="utf-8")
            ActionLock(path).load()
            ActionLock(path, self.SOURCE).load()
            with self.assertRaisesRegex(ValueError, "source changed"):
                ActionLock(path, "https://other.test").load()
            with self.assertRaisesRegex(ValueError, "source changed"):
                ActionLock(path, spec="openapi.json").load()

    def test_an_invalid_lock_is_refused(self) -> None:
        """
        Check that a lock with another version raises ValueError.
        """
        directory: str
        with tempfile.TemporaryDirectory() as directory:
            path: Path = Path(directory) / "discovered-actions.json"
            path.write_text('{"version": 2, "actions": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid discovered-actions lock"):
                ActionLock(path).load()


if __name__ == "__main__":
    unittest.main()
