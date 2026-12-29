import json
import os
from pathlib import Path
from typing import Any
from typing import Dict
from typing import ItemsView
from typing import List
from typing import Optional
from typing import Set
from typing import TextIO
from typing import Tuple
from typing import ValuesView

from filelock import FileLock

from nsdeploy.commerce.steward import add_to_private_network
from nsdeploy.plan.deployment_plan import DeploymentPlan


class StewardConfig:
    """
    Builds the operator-side files of served sites: the private steward HOCON of a site, and the steward manifest
    that lists the private stewards of every site in a directory.

    The private steward is a Neuro-SAN network that represents the site operator. It fetches and runs public agent
    networks by URL through the `nsdeploy.connection.public_network_gateway.PublicAgentNetworkGateway` coded tool.
    """

    DEFAULT_PRIVATE_STEWARD_MAX_EXECUTION_SECONDS: int = 3600
    MANIFEST_NAME: str = "manifest.hocon"
    MANIFEST_LOCK_NAME: str = "manifest.hocon.lock"

    @staticmethod
    # pylint: disable-next=too-many-locals
    def build_private_steward_hocon(plan: DeploymentPlan, site_base: str,
                                    known_public_sites: Optional[Dict[str, str]] = None) -> str:
        """
        Create the standard Neuro-SAN network used by the site's operator.

        The gateway accepts a public site URL at run time. This deliberately avoids turning the steward into a
        generated allow-list: public sites are web destinations, while the operator's environment owns the deny
        policy.

        :param plan: The deployment plan of the site.
        :param site_base: The public base URL of the site, or an empty string.
        :param known_public_sites: Other known public sites, by network name, or None.
        :return: The private steward network as HOCON text.
        """
        plan_meta: Dict[str, Any] = plan.metadata()
        meta_description: Any = plan_meta.get("description")
        description: str = meta_description or plan.network_name
        site_root: str = site_base.rstrip("/")
        public_sites: Dict[str, str] = StewardConfig.collect_public_sites(plan, site_base, known_public_sites)
        site_lines: List[str] = []
        name: str
        url: str
        # Describe each public site on its own line for the instructions and the gateway parameters.
        for name, url in public_sites.items():
            site_lines.append(f"- {name}: {url}")
        public_site_lines: str = "\n".join(site_lines)
        site_values: ValuesView[str] = public_sites.values()
        site_urls: List[str] = list(site_values)
        gateway_parameters: Dict[str, Any] = {
            "type": "object",
            "properties": {
                "site_url": {
                    "type": "string",
                    "description": (
                        "Public nsDeploy site URL or its /mcp endpoint. Known public sites:\n"
                        + public_site_lines
                        + "\nUse an exact URL from this directory; never invent a hostname."
                    ),
                    "examples": site_urls,
                },
                "request": {"type": "string", "description": "The request to make on behalf of the site operator."},
            },
            "required": ["site_url", "request"],
        }
        manifest_url: str = "agent-manifest.json"
        mcp_fallback: Optional[str] = None
        if site_base:
            manifest_url = f"{site_root}/agent-manifest.json"
            mcp_fallback = f"{site_root}/mcp"
        metadata: Dict[str, Any] = {
            "description": f"Private steward for {plan.network_name}. {description}",
            "steward_kind": "private",
            "public_network": plan.network_name,
            "public_site": site_root,
            "public_execution": {
                "mode": "fetch-and-run",
                "manifest": manifest_url,
                "mcp_fallback": mcp_fallback,
            },
            "public_sites": public_sites,
            "private_web_policy": {
                "mode": "open",
                "denied_origins": [],
                "denied_networks": [],
                "note": "Open web reachability. Set NSDEPLOY_STEWARD_DENY_ORIGINS for local policy.",
            },
        }
        metadata_json: str = json.dumps(metadata, indent=2)
        instructions_json: str = json.dumps(
            f"""\
You are the private steward for the operator of the public network. \
You may fetch and run any public agent network by URL through public_agent_mcp_gateway. \
For known sites, use the exact URL in this directory:
{public_site_lines}
Never invent example domains or hostnames. If the needed site is not in the directory, \
ask the operator for its public URL before calling it. \
After the operator confirms an action, call the relevant known public sites rather than \
returning a generic plan. \
Do not claim an action was completed unless the remote site returned a result. \
Ask for confirmation before irreversible actions.\
""",
        )
        parameters_json: str = json.dumps(gateway_parameters, indent=8)
        result: str = """\
{
  "llm_config": {"model_name": "gpt-4o"},
  "max_execution_seconds": %d,
  "metadata": %s,
  "tools": [
    {
      "name": "private_steward",
      "function": {
        "description": "Represent the site operator in the public agent web. \
Delegate public-site work through the MCP gateway."
      },
      "instructions": %s,
      "tools": ["public_agent_mcp_gateway"]
    },
    {
      "name": "public_agent_mcp_gateway",
      "function": {
        "description": "Fetch and run any trusted public nsDeploy agent network locally. \
The site URL is checked against the local deny policy; MCP is a legacy fallback.",
        "parameters": %s
      },
      "class": "nsdeploy.connection.public_network_gateway.PublicAgentNetworkGateway"
    }
  ]
}
""" % (
            StewardConfig.DEFAULT_PRIVATE_STEWARD_MAX_EXECUTION_SECONDS,
            metadata_json,
            instructions_json,
            parameters_json,
        )
        commerce_value: Any = plan.config.get("private_commerce")
        commerce: Dict[str, Any] = commerce_value or {}
        steward_name: Any = commerce.get("steward")
        parsed_result: Dict[str, Any] = {}
        private_network: Dict[str, Any] = {}
        network_json: str = ""
        if steward_name == "butterpink_family":
            parsed_result = json.loads(result)
            private_network = add_to_private_network(parsed_result)
            network_json = json.dumps(private_network, indent=2)
            result = network_json + "\n"
        return result

    @staticmethod
    def collect_public_sites(plan: DeploymentPlan, site_base: str,
                             known_public_sites: Optional[Dict[str, str]]) -> Dict[str, str]:
        """
        Collect the public site directory of the private steward, by network name.

        The known sites come first, sorted by name, then the site itself, then the plan's links, sorted by name. A
        later entry replaces an earlier one of the same name.

        :param plan: The deployment plan of the site.
        :param site_base: The public base URL of the site, or an empty string.
        :param known_public_sites: Other known public sites, by network name, or None.
        :return: The public site URLs, by network name, without trailing slashes.
        """
        known_sites: Dict[str, str] = known_public_sites or {}
        known_items: ItemsView[str, str] = known_sites.items()
        sorted_known: List[Tuple[str, str]] = sorted(known_items)
        public_sites: Dict[str, str] = {}
        name: str
        url: Any
        # Keep each known site that has a name and a non-blank URL.
        for name, url in sorted_known:
            url_text: str = str(url)
            stripped_url: str = url_text.strip()
            if name and stripped_url:
                public_sites[name] = url_text.rstrip("/")
        if site_base:
            site_root: str = site_base.rstrip("/")
            public_sites[plan.network_name] = f"{site_root}/{plan.network_name}"
        link_items: ItemsView[str, str] = plan.links.items()
        sorted_links: List[Tuple[str, str]] = sorted(link_items)
        link_url: str
        # Add each link of the plan; a link replaces a known site of the same name.
        for name, link_url in sorted_links:
            public_sites[name] = link_url.rstrip("/")
        return public_sites

    @staticmethod
    def write_private_steward_manifest(manifest_dir: Path, active_networks: Optional[List[str]] = None) -> Path:
        """
        Write a Neuro-SAN manifest for every generated private steward below the manifest directory.

        Cailville launches several deployments concurrently, so the scan and the write are locked across processes
        with the lock file `manifest.hocon.lock` beside the manifest. Without the lock, a deployment that scans before
        another one adds its steward could write last and drop that steward. Manifest entries are relative to the
        manifest directory, which keeps the generated studio registry portable and readable.

        :param manifest_dir: The directory that holds one bundle directory per site.
        :param active_networks: The names of the bundle directories to list, or None to list them all.
        :return: The path of the written `manifest.hocon`.
        :raises OSError: If the directory cannot be created or listed, or the manifest cannot be written.
        """
        manifest_dir = manifest_dir.resolve()
        manifest_dir.mkdir(parents=True, exist_ok=True)
        manifest_path: Path = manifest_dir / StewardConfig.MANIFEST_NAME
        lock_path: Path = manifest_dir / StewardConfig.MANIFEST_LOCK_NAME
        active: Optional[Set[str]] = None
        if active_networks is not None:
            active = set(active_networks)
        lock: FileLock = FileLock(lock_path)
        content: str = ""
        handle: TextIO
        fd: int = -1
        # The lock waits for a concurrent deployment to finish its own scan and write.
        with lock:
            content = StewardConfig.build_manifest_text(manifest_dir, active)
            with manifest_path.open("w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                fd = handle.fileno()
                os.fsync(fd)
        return manifest_path

    @staticmethod
    def build_manifest_text(manifest_dir: Path, active: Optional[Set[str]]) -> str:
        """
        Build the text of the manifest from the steward files found below the manifest directory.

        :param manifest_dir: The resolved directory that holds one bundle directory per site.
        :param active: The names of the bundle directories to list, or None to list them all.
        :return: The manifest text, a HOCON object with one entry per steward file.
        :raises OSError: If the directory cannot be listed.
        """
        steward_files: List[Path] = StewardConfig.find_steward_files(manifest_dir, active)
        lines: List[str] = ["{"]
        path: Path
        # List each steward file relative to the manifest directory.
        for path in steward_files:
            relative: Path = path.relative_to(manifest_dir)
            relative_text: str = relative.as_posix()
            quoted: str = json.dumps(relative_text)
            lines.append(f"  {quoted}: true,")
        lines.append("}")
        joined_lines: str = "\n".join(lines)
        return joined_lines + "\n"

    @staticmethod
    def find_steward_files(manifest_dir: Path, active: Optional[Set[str]]) -> List[Path]:
        """
        Find the private steward files of the bundle directories below the manifest directory.

        :param manifest_dir: The resolved directory that holds one bundle directory per site.
        :param active: The names of the bundle directories to search, or None to search them all.
        :return: The resolved paths of the steward files, sorted.
        :raises OSError: If the directory cannot be listed.
        """
        steward_files: List[Path] = []
        bundle_dir: Path
        # Search each selected bundle directory.
        for bundle_dir in manifest_dir.iterdir():
            if not bundle_dir.is_dir():
                continue
            if active is not None and bundle_dir.name not in active:
                continue
            path: Path
            # Keep each steward file of the bundle directory.
            for path in bundle_dir.glob("*_private_steward.hocon"):
                if path.is_file():
                    resolved: Path = path.resolve()
                    steward_files.append(resolved)
        steward_files.sort()
        return steward_files
