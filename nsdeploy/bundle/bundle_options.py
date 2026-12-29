from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from nsdeploy.bundle.theme import ThemeSpec


class BundleOptions:  # pylint: disable=too-many-instance-attributes; one attribute per build option
    """
    Holds the read-only build options of a site bundle.

    The options describe what to build. How the site is hosted is the business of a `HostingProfile`, so these
    options have no static-bundle switch. The options are set once by the constructor and read through getters.
    """

    # pylint: disable-next=too-many-arguments,too-many-locals
    def __init__(self, *,
                 mock_router: str = "",
                 byok_router: str = "",
                 site_base: str = "",
                 cruse: bool = True,
                 theme: Optional[ThemeSpec] = None,
                 site_source_dir: Optional[Path] = None,
                 private_steward_sites: Optional[Dict[str, str]] = None,
                 runtime_dir: Optional[Path] = None,
                 actions_file: Optional[Path] = None,
                 action_pages: Optional[List[str]] = None,
                 action_modules: Optional[List[str]] = None,
                 action_caller_origins: Optional[List[str]] = None,
                 action_host_page: bool = False,
                 discovered_actions: Optional[Dict[str, Any]] = None,
                 mock_llm: bool = False,
                 ts_package: bool = True) -> None:
        """
        Set the build options.

        :param mock_router: The URL of the mock LLM router.
        :param byok_router: The URL of the BYOK LLM proxy.
        :param site_base: The public base URL of the site, or an empty string.
        :param cruse: Whether to append the CRUSE directive to every agent's instructions.
        :param theme: The site theme; the default theme when None.
        :param site_source_dir: The editable site source with `assets/`, `actions.js` and `site.js`, if any.
        :param private_steward_sites: Public site URLs by network name, for the private steward of a served site.
        :param runtime_dir: The browser runtime to copy into a static bundle; the packaged runtime when None.
        :param actions_file: The site's JavaScript action adapter, if it is not `actions.js` in the site source.
        :param action_pages: The existing application routes whose forms are discovered as actions.
        :param action_modules: The existing JavaScript modules registered as actions.
        :param action_caller_origins: The origins allowed to call the site's actions.
        :param action_host_page: Whether the agent widget is embedded beside the native forms of a host page.
        :param discovered_actions: The catalog of discovered actions, if any.
        :param mock_llm: Whether the site defaults to the mock LLM router.
        :param ts_package: Whether a static bundle loads the runtime on the neuro-san TS package.
        """
        self._mock_router: str = mock_router
        self._byok_router: str = byok_router
        self._site_base: str = site_base
        self._cruse: bool = cruse
        self._theme: ThemeSpec = theme or ThemeSpec()
        self._site_source_dir: Optional[Path] = site_source_dir
        self._private_steward_sites: Optional[Dict[str, str]] = private_steward_sites
        self._runtime_dir: Optional[Path] = runtime_dir
        self._actions_file: Optional[Path] = actions_file
        self._action_pages: Optional[List[str]] = action_pages
        self._action_modules: Optional[List[str]] = action_modules
        self._action_caller_origins: Optional[List[str]] = action_caller_origins
        self._action_host_page: bool = action_host_page
        self._discovered_actions: Optional[Dict[str, Any]] = discovered_actions
        self._mock_llm: bool = mock_llm
        self._ts_package: bool = ts_package

    def get_mock_router(self) -> str:
        """
        Return the option `mock_router`.

        :return: The URL of the mock LLM router.
        """
        return self._mock_router

    def get_byok_router(self) -> str:
        """
        Return the option `byok_router`.

        :return: The URL of the BYOK LLM proxy.
        """
        return self._byok_router

    def get_site_base(self) -> str:
        """
        Return the option `site_base`.

        :return: The public base URL of the site, or an empty string.
        """
        return self._site_base

    def get_cruse(self) -> bool:
        """
        Return the option `cruse`.

        :return: Whether to append the CRUSE directive to every agent's instructions.
        """
        return self._cruse

    def get_theme(self) -> ThemeSpec:
        """
        Return the option `theme`.

        :return: The site theme.
        """
        return self._theme

    def get_site_source_dir(self) -> Optional[Path]:
        """
        Return the option `site_source_dir`.

        :return: The editable site source with `assets/`, `actions.js` and `site.js`, if any.
        """
        return self._site_source_dir

    def get_private_steward_sites(self) -> Optional[Dict[str, str]]:
        """
        Return the option `private_steward_sites`.

        :return: Public site URLs by network name, for the private steward of a served site.
        """
        return self._private_steward_sites

    def get_runtime_dir(self) -> Optional[Path]:
        """
        Return the option `runtime_dir`.

        :return: The browser runtime to copy into a static bundle; the packaged runtime when None.
        """
        return self._runtime_dir

    def get_actions_file(self) -> Optional[Path]:
        """
        Return the option `actions_file`.

        :return: The site's JavaScript action adapter, if it is not `actions.js` in the site source.
        """
        return self._actions_file

    def get_action_pages(self) -> Optional[List[str]]:
        """
        Return the option `action_pages`.

        :return: The existing application routes whose forms are discovered as actions.
        """
        return self._action_pages

    def get_action_modules(self) -> Optional[List[str]]:
        """
        Return the option `action_modules`.

        :return: The existing JavaScript modules registered as actions.
        """
        return self._action_modules

    def get_action_caller_origins(self) -> Optional[List[str]]:
        """
        Return the option `action_caller_origins`.

        :return: The origins allowed to call the site's actions.
        """
        return self._action_caller_origins

    def get_action_host_page(self) -> bool:
        """
        Return the option `action_host_page`.

        :return: Whether the agent widget is embedded beside the native forms of a host page.
        """
        return self._action_host_page

    def get_discovered_actions(self) -> Optional[Dict[str, Any]]:
        """
        Return the option `discovered_actions`.

        :return: The catalog of discovered actions, if any.
        """
        return self._discovered_actions

    def get_mock_llm(self) -> bool:
        """
        Return the option `mock_llm`.

        :return: Whether the site defaults to the mock LLM router.
        """
        return self._mock_llm

    def get_ts_package(self) -> bool:
        """
        Return the option `ts_package`.

        :return: Whether a static bundle loads the runtime on the neuro-san TS package.
        """
        return self._ts_package
