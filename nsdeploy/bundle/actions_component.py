import json
import re
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from urllib.parse import urlsplit

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.form_actions import action_discovery_config


class ActionsComponent:
    """
    Builds the browser actions of a site: the `actions` section of the manifest, `actions.js`,
    `discovered-actions.json`, `action-bridge.html`, and the report lines about them.

    Site-owned JavaScript is loaded only on its own origin. Peer callers learn the action schemas through the
    bridge page, never by importing foreign executable code.
    """

    BRIDGE: str = "./action-bridge.html"

    @staticmethod
    def action_source(options: BundleOptions) -> Optional[Path]:
        """
        Find the site's JavaScript action adapter.

        :param options: The build options.
        :return: The explicit adapter, else `actions.js` of the site source, else None. The file may not exist.
        """
        site_source_dir: Optional[Path] = options.get_site_source_dir()
        if options.get_actions_file():
            return options.get_actions_file()
        return site_source_dir / "actions.js" if site_source_dir else None

    @staticmethod
    def has_adapter(options: BundleOptions) -> bool:
        """
        Tell whether the site has a JavaScript action adapter file.

        :param options: The build options.
        :return: True if the adapter file exists.
        """
        source: Optional[Path] = ActionsComponent.action_source(options)
        return bool(source and source.is_file())

    @staticmethod
    def section(options: BundleOptions) -> Optional[Dict[str, Any]]:
        """
        Build the `actions` section of the manifest.

        :param options: The build options.
        :return: The section, or None when the site has no actions.
        :raises ValueError: If an action page, module or caller origin is malformed.
        """
        discovered: Optional[Dict[str, Any]] = options.get_discovered_actions()
        discovery: Dict[str, Any] = action_discovery_config(
            options.get_action_pages(), options.get_action_modules(), options.get_action_caller_origins(),
            options.get_action_host_page(), bool(discovered))
        section: Optional[Dict[str, Any]] = None
        if discovery:
            section = {"version": 1, "bridge": ActionsComponent.BRIDGE}
            section.update(discovery)
        if discovered:
            section["catalog"] = "./discovered-actions.json"
        if ActionsComponent.has_adapter(options):
            if section is None:
                section = {"version": 1, "bridge": ActionsComponent.BRIDGE}
            section["module"] = "./actions.js"
        return section

    @staticmethod
    def files(options: BundleOptions, section: Optional[Dict[str, Any]]) -> List[BundleFile]:
        """
        Build the action files of the site.

        :param options: The build options.
        :param section: The `actions` section of the manifest, or None.
        :return: `discovered-actions.json`, the copy of the adapter as `actions.js` and `action-bridge.html`, as
            far as the site has them.
        """
        files: List[BundleFile] = []
        discovered: Optional[Dict[str, Any]] = options.get_discovered_actions()
        if discovered:
            files.append(BundleFile("discovered-actions.json", json.dumps(discovered, indent=2)))
        if ActionsComponent.has_adapter(options):
            files.append(BundleFile("actions.js", ActionsComponent.action_source(options).read_bytes()))
        if section is not None:
            files.append(BundleFile("action-bridge.html", """\
<!doctype html><html><head><meta charset="utf-8"><title>Review site action</title>\
<meta name="viewport" content="width=device-width,initial-scale=1"></head>\
<body><p>Site action connection. You may sign in on this site in another tab, then return here.</p>\
<script type="module" src="./runtime/action-bridge.js"></script></body></html>\
"""))
        return files

    @staticmethod
    def notes(options: BundleOptions, section: Optional[Dict[str, Any]]) -> List[str]:
        """
        Describe the action setup of the site for the developer.

        :param options: The build options.
        :param section: The `actions` section of the manifest, or None.
        :return: The report lines.
        """
        if section is None:
            return ["browser actions: NONE configured. Chat/forms collect information only. "
                    "Use --action-site for public external forms/APIs, --action-page for existing routes, "
                    "--action-host-page for an embedded widget, "
                    "or --actions/--action-module for JavaScript. --site-url does not identify an action source."]
        discovered: Optional[Dict[str, Any]] = options.get_discovered_actions()
        pages: List[str] = options.get_action_pages() or []
        modules: List[str] = options.get_action_modules() or []
        enabled_count: int = 0
        action: Dict[str, Any]
        # Count the discovered operations that are explicitly enabled.
        for action in (discovered or {}).get("actions", []):
            if action.get("enabled") is True:
                enabled_count += 1
        notes: List[str] = [
            "browser actions: " + ("adapter; " if ActionsComponent.has_adapter(options) else "")
            + (f"{enabled_count} discovered operation(s); " if discovered else "")
            + f"{len(pages)} form page(s), {len(modules)} existing module(s); "
            + "capabilities checked on the owning origin at runtime"]
        if options.get_action_host_page():
            notes.append("host-page forms: local only; embed the widget beside existing native forms. "
                         "Remote callers need --action-page routes or a registered module.")
        if (pages or discovered) and not options.get_action_caller_origins():
            notes.append("form actions: remote access disabled; use --action-caller-origin to allow a caller.")
        return notes

    @staticmethod
    def page_warnings(options: BundleOptions, index_html: str) -> List[str]:
        """
        Warn about action pages that point at the generated agent page, which has no native forms.

        :param options: The build options.
        :param index_html: The generated `index.html`.
        :return: One warning line for each such action page.
        """
        warnings: List[str] = []
        generated_path: str = urlsplit(options.get_site_base()).path.rstrip("/")
        page: str
        # Compare each action page with the path of the generated page.
        for page in options.get_action_pages() or []:
            path: str = urlsplit(page).path.rstrip("/")
            if path in (generated_path, generated_path + "/index.html") and not re.search(r"<form\b", index_html, re.I):
                warnings.append(f"WARNING: --action-page {page} targets the generated agent page, which has no "
                                "native forms. Point discovery at an existing application route on this origin.")
        return warnings
