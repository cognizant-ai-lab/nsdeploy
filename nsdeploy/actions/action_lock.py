import json
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Union


class ActionLock:
    """
    Keeps the discovered-actions lock file: the publisher-reviewed record of which actions a site offers.

    One instance stands for one lock file and the sources it must match, the start URL and the
    OpenAPI specification given for this build. The instance holds the lock document, either loaded
    from the file or recorded from a fresh discovery (see `ActionDiscovery`). An action is offered
    only when the publisher has enabled it, in the lock or on the command line.
    """

    VERSION: int = 1

    def __init__(self, lock_path: Union[str, Path], site: Optional[str] = None, spec: Optional[str] = None) -> None:
        """
        Prepare the lock for one build.

        :param lock_path: The path of the discovered-actions lock file.
        :param site: The public start URL given for this build, or None.
        :param spec: The OpenAPI JSON path or URL given for this build, or None.
        """
        self._path: Path = Path(lock_path)
        self._site: Optional[str] = site
        self._spec: Optional[str] = spec
        self._doc: Dict[str, Any] = {}

    def get_site(self) -> Optional[str]:
        """
        Get the start URL given for this build.

        :return: The public start URL, or None.
        """
        return self._site

    def get_spec(self) -> Optional[str]:
        """
        Get the OpenAPI specification given for this build.

        :return: The OpenAPI JSON path or URL, or None.
        """
        return self._spec

    def exists(self) -> bool:
        """
        Tell whether the lock file exists.

        :return: True if the lock file exists.
        """
        return self._path.exists()

    def load(self) -> None:
        """
        Read the existing lock file and check that it was made from the sources given for this build.

        :raises ValueError: If the lock is invalid or a given source differs from the recorded one.
        :raises OSError: If the lock file cannot be read.
        """
        text: str = self._path.read_text(encoding="utf-8")
        doc: Dict[str, Any] = json.loads(text)
        # A valid lock has the current version and a list of actions.
        if doc.get("version") != ActionLock.VERSION or not isinstance(doc.get("actions"), list):
            raise ValueError("Invalid discovered-actions lock file.")
        # Each source given for this build must match the source the lock was made from.
        if (self._site and self._site != doc.get("source")) or (self._spec and str(self._spec) != doc.get("spec")):
            raise ValueError("Action source changed; use --action-refresh to rediscover and review.")
        self._doc = doc

    def record(self, doc: Dict[str, Any]) -> None:
        """
        Replace the lock document with the result of a fresh discovery.

        :param doc: The discovery lock document, as returned by `ActionDiscovery.discover_without_action_lock()`.
        """
        self._doc = doc

    def review(self, include_all: bool, allow: Sequence[str]) -> Dict[str, Any]:
        """
        Apply the publisher's enablement choices, write the lock file and report what is enabled.

        Call this after `load()` or `record()` has set the lock document.

        :param include_all: Whether to enable every discovered action.
        :param allow: Names of actions to enable.
        :return: The lock document.
        :raises ValueError: On unknown names in allow, or when no action is enabled.
        :raises OSError: If the lock file cannot be written.
        """
        actions: List[Dict[str, Any]] = self._doc.get("actions")
        ActionLock._enable(actions, include_all, allow)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        serialized: str = json.dumps(self._doc, indent=2, ensure_ascii=False)
        content: str = serialized + "\n"
        self._path.write_text(content, encoding="utf-8")
        count: int = ActionLock._enabled_count(actions)
        print(f"   discovered actions: {count}/{len(actions)} enabled; review {self._path}")
        issue: Dict[str, Any]
        # Show each discovery note, so the publisher sees what was left out.
        for issue in self._doc.get("issues", []):
            print(f"   discovery note: {issue.get('source')}: {issue.get('reason')}")
        if not count:
            raise ValueError(f"No discovered actions enabled. Review {self._path}, set selected enabled fields to "
                             "true, or use --action-allow NAME. --action-include-all enables all supported "
                             "candidates for a test site.")
        return self._doc

    @staticmethod
    def _enable(actions: List[Dict[str, Any]], include_all: bool, allow: Sequence[str]) -> None:
        """
        Enable the actions the publisher chose on the command line.

        :param actions: The lock's actions. Changed in place.
        :param include_all: Whether to enable every action.
        :param allow: Names of actions to enable.
        :raises ValueError: If a name in allow is not a discovered action.
        """
        names: Set[str] = set()
        action: Dict[str, Any]
        # Collect the discovered names, to find names that match no action.
        for action in actions:
            names.add(action.get("name"))
        unknown: Set[str] = set(allow) - names
        if unknown:
            ordered: List[str] = sorted(unknown)
            listed: str = ", ".join(ordered)
            raise ValueError("Unknown --action-allow names: " + listed)
        # Enabling only adds: an action enabled in the lock stays enabled.
        for action in actions:
            # Enable every action with --action-include-all; otherwise enable only the --action-allow names.
            if include_all or action.get("name") in allow:
                action["enabled"] = True

    @staticmethod
    def _enabled_count(actions: List[Dict[str, Any]]) -> int:
        """
        Count the enabled actions.

        :param actions: The lock's actions.
        :return: The number of actions whose "enabled" value is exactly true.
        """
        count: int = 0
        action: Dict[str, Any]
        # Only a JSON true enables an action; a string such as "yes" does not.
        for action in actions:
            if action.get("enabled") is True:
                count += 1
        return count
