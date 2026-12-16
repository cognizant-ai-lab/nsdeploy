import json
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Union

from nsdeploy.actions.action_discovery import ActionDiscovery
from nsdeploy.actions.public_url import PublicUrl


class ActionLock:
    """
    Keeps the discovered-actions lock file: the publisher-reviewed record of which actions a site offers.

    The first build discovers the actions and writes the lock. Later builds reuse the lock, so the
    actions do not change unless the publisher asks for a refresh. An action is offered only when
    the publisher has enabled it, in the lock or on the command line.
    """

    VERSION: int = 1

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def prepare(lock_path: Union[str, Path], site: Optional[str] = None, spec: Optional[str] = None,
                site_url: str = "", refresh: bool = False, include_all: bool = False,
                allow: Sequence[str] = (), max_pages: int = 6) -> Dict[str, Any]:
        """
        Load or (re)discover the action lock, apply enablement choices and write it back.

        :param lock_path: The path of the discovered-actions lock file.
        :param site: The public start URL for discovery.
        :param spec: Optional OpenAPI JSON path or URL.
        :param site_url: The publishing site URL used for CORS probes.
        :param refresh: Whether to rediscover even if a lock file exists.
        :param include_all: Whether to enable every discovered action.
        :param allow: Names of actions to enable.
        :param max_pages: The maximum number of pages to visit during discovery.
        :return: The lock document.
        :raises ValueError: On an invalid lock, changed source, unknown names, or no enabled actions.
        """
        path: Path = Path(lock_path)
        doc: Dict[str, Any] = {}
        # Reuse an existing lock unless the publisher asked to rediscover.
        if path.exists() and not refresh:
            doc = ActionLock._load(path, site, spec)
        else:
            if not site:
                raise ValueError("--action-site is required for initial discovery or refresh.")
            doc = ActionDiscovery.discover(site, spec, site_url, max_pages)
        actions: List[Dict[str, Any]] = doc.get("actions")
        ActionLock._enable(actions, include_all, allow)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        count: int = ActionLock._enabled_count(actions)
        print(f"   discovered actions: {count}/{len(actions)} enabled; review {path}")
        issue: Dict[str, Any]
        # Show each discovery note, so the publisher sees what was left out.
        for issue in doc.get("issues", []):
            print(f"   discovery note: {issue.get('source')}: {issue.get('reason')}")
        if not count:
            raise ValueError(f"No discovered actions enabled. Review {path}, set selected enabled fields to true, "
                             "or use --action-allow NAME. --action-include-all enables all supported candidates "
                             "for a test site.")
        site_origin: Optional[str] = PublicUrl.origin(site_url) if site_url else None
        if doc.get("siteOrigin") != site_origin:
            print("   WARNING: publishing origin differs from the discovery checks; browser CORS needs verification.")
        return doc

    @staticmethod
    def _load(path: Path, site: Optional[str], spec: Optional[str]) -> Dict[str, Any]:
        """
        Read an existing lock and check that it was made from the same sources.

        :param path: The lock file path.
        :param site: The start URL given for this build, or None.
        :param spec: The OpenAPI path or URL given for this build, or None.
        :return: The lock document.
        :raises ValueError: If the lock is invalid or a given source differs from the recorded one.
        """
        doc: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        # A valid lock has the current version and a list of actions.
        if doc.get("version") != ActionLock.VERSION or not isinstance(doc.get("actions"), list):
            raise ValueError("Invalid discovered-actions lock file.")
        # Each source given for this build must match the source the lock was made from.
        if (site and site != doc.get("source")) or (spec and str(spec) != doc.get("spec")):
            raise ValueError("Action source changed; use --action-refresh to rediscover and review.")
        return doc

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
            raise ValueError("Unknown --action-allow names: " + ", ".join(sorted(unknown)))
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
