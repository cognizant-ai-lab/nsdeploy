from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from nsdeploy.theme import ThemeSpec


@dataclass(frozen=True)
class BundleOptions:  # pylint: disable=too-many-instance-attributes; plain record
    """
    Holds the read-only build options of a site bundle.

    The options describe what to build. How the site is hosted is the business of a `HostingProfile`, so these
    options have no static-bundle switch.
    """

    # The URL of the mock LLM router.
    mock_router: str = ""
    # The URL of the BYOK LLM proxy.
    byok_router: str = ""
    # The public base URL of the site, or an empty string.
    site_base: str = ""
    # Whether to append the CRUSE directive to every agent's instructions.
    cruse: bool = True
    # The site theme.
    theme: ThemeSpec = field(default_factory=ThemeSpec)
    # The editable site source with `assets/`, `actions.js` and `site.js`, if any.
    site_source_dir: Optional[Path] = None
    # Public site URLs by network name, for the private steward of a served site.
    private_steward_sites: Optional[Dict[str, str]] = None
    # The browser runtime to copy into a static bundle; the packaged runtime when None.
    runtime_dir: Optional[Path] = None
    # The site's JavaScript action adapter, if it is not `actions.js` in the site source.
    actions_file: Optional[Path] = None
    # The existing application routes whose forms are discovered as actions.
    action_pages: Optional[List[str]] = None
    # The existing JavaScript modules registered as actions.
    action_modules: Optional[List[str]] = None
    # The origins allowed to call the site's actions.
    action_caller_origins: Optional[List[str]] = None
    # Whether the agent widget is embedded beside the native forms of a host page.
    action_host_page: bool = False
    # The catalog of discovered actions, if any.
    discovered_actions: Optional[Dict[str, Any]] = None
    # Whether the site defaults to the mock LLM router.
    mock_llm: bool = False
    # Whether a static bundle loads the runtime on the neuro-san TS package.
    ts_package: bool = True
