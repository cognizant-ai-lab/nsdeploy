import json
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from nsdeploy.bundle.actions_component import ActionsComponent
from nsdeploy.bundle.agent_mcp_metadata import AgentMcpMetadata
from nsdeploy.bundle.branding import Branding
from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.bundle_options import BundleOptions
from nsdeploy.bundle.bundle_output import BundleOutput
from nsdeploy.bundle.bundle_writer import BundleWriter
from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.bundle.links_file import LinksFile
from nsdeploy.bundle.manifest_builder import ManifestBuilder
from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.bundle.page_builder import PageBuilder
from nsdeploy.bundle.runtime_copier import RuntimeCopier
from nsdeploy.bundle.site_source_files import SiteSourceFiles
from nsdeploy.bundle.theme_css import ThemeCss
from nsdeploy.deployment_plan import DeploymentPlan
from nsdeploy.generate import build_private_steward_hocon
from nsdeploy.generate import write_private_steward_manifest
from nsdeploy.theme import ThemeSpec


class BundleGenerator:
    """
    Generates a site bundle: runs the components, collects their files, the manifest and the report lines, and
    has `BundleWriter` write the result.

    The build options say what to build and the hosting profile says how the site is hosted, so the same generator
    builds a static bundle and a served site.
    """

    LEGACY_STEWARD: str = "private-steward.hocon"

    @staticmethod
    def generate(plan: DeploymentPlan, options: BundleOptions, profile: HostingProfile,
                 out_dir: Path) -> BundleOutput:
        """
        Build a bundle and write it to its directory.

        :param plan: The deployment plan.
        :param options: The build options.
        :param profile: The hosting profile.
        :param out_dir: The bundle directory.
        :return: The written output.
        :raises ValueError: If an action page, module or caller origin is malformed, or a linked directory of the
            runtime or asset tree contains itself. Nothing is written then.
        :raises OSError: If a source file cannot be read, in which case nothing is written, or the bundle cannot be
            written.
        """
        writer: BundleWriter = BundleWriter(out_dir)
        previous_links: Any = writer.read_json(LinksFile.PATH)
        output: BundleOutput = BundleGenerator.build(plan, options, profile, previous_links)
        writer.write(output)
        # The steward manifest lists the stewards of every bundle beside this one, so it is refreshed after the
        # write. A static build does not create it, but refreshes an existing one to drop its stale entry.
        if profile.writes_private_steward() or (out_dir.parent / "manifest.hocon").is_file():
            write_private_steward_manifest(out_dir.parent)
        return output

    @staticmethod
    # pylint: disable-next=too-many-locals  # one typed local per bundle file
    def build(plan: DeploymentPlan, options: BundleOptions, profile: HostingProfile,
              previous_links: Any) -> BundleOutput:
        """
        Build every file of a bundle without writing anything.

        :param plan: The deployment plan.
        :param options: The build options.
        :param profile: The hosting profile.
        :param previous_links: The parsed earlier `links.json` of the bundle, or an empty dictionary.
        :return: The output.
        :raises ValueError: If an action page, module or caller origin is malformed, or a linked directory of the
            runtime or asset tree contains itself.
        :raises OSError: If a file of the runtime, the site source or the actions adapter cannot be read.
        """
        theme: ThemeSpec = options.get_theme()
        site_base: str = options.get_site_base()
        actions: Optional[Dict[str, Any]] = ActionsComponent.section(options)
        manifest: Dict[str, Any] = ManifestBuilder.build(plan, options, profile)
        if actions is not None:
            manifest["actions"] = actions
        agent_mcp: Dict[str, Any] = AgentMcpMetadata.build(plan, site_base, profile)
        network_config: Dict[str, Any] = NetworkConfigBuilder.build(plan, options, profile)
        brand: str = Branding.display(plan, theme)
        index_html: str = PageBuilder.build(theme, brand, profile)

        site_source_dir: Optional[Path] = options.get_site_source_dir()
        files: List[BundleFile] = SiteSourceFiles.build(site_source_dir)
        action_files: List[BundleFile] = ActionsComponent.files(options, actions)
        files.extend(action_files)
        network_file: BundleFile = BundleGenerator.json_file(f"{plan.network_name}.network.json", network_config)
        files.append(network_file)
        manifest_file: BundleFile = BundleGenerator.json_file("agent-manifest.json", manifest)
        files.append(manifest_file)
        agent_mcp_file: BundleFile = BundleGenerator.json_file("agent-mcp.json", agent_mcp)
        files.append(agent_mcp_file)
        linking: Optional[Dict[str, Any]] = manifest.get("linking")
        linking_file: BundleFile = BundleGenerator.json_file(".well-known/nsdeploy.json", linking)
        files.append(linking_file)
        well_known_agent_file: BundleFile = BundleGenerator.json_file(".well-known/nsdeploy-agent.json", agent_mcp)
        files.append(well_known_agent_file)
        links_file: BundleFile = LinksFile.build(plan, previous_links)
        files.append(links_file)
        index_file: BundleFile = BundleFile("index.html", index_html)
        files.append(index_file)
        theme_css: str = ThemeCss.build(theme)
        theme_css_file: BundleFile = BundleFile("theme.css", theme_css)
        files.append(theme_css_file)
        theme_dict: Dict[str, Any] = theme.to_dict()
        theme_json_file: BundleFile = BundleGenerator.json_file("theme.json", theme_dict)
        files.append(theme_json_file)
        runtime_files: List[BundleFile] = []
        if profile.copies_runtime():
            runtime_files = RuntimeCopier.build(options)
            files.extend(runtime_files)
        hosting_files: List[BundleFile] = BundleGenerator.hosting_files(plan, options, profile)
        files.extend(hosting_files)
        removed_paths: List[str] = BundleGenerator.add_private_steward(plan, options, profile, files)

        notes: List[str] = ActionsComponent.notes(options, actions)
        warnings: List[str] = ActionsComponent.page_warnings(options, index_html)
        notes.extend(warnings)
        return BundleOutput(files, removed_paths, manifest, notes)

    @staticmethod
    def hosting_files(plan: DeploymentPlan, options: BundleOptions, profile: HostingProfile) -> List[BundleFile]:
        """
        Build the files that configure the web host of the site.

        :param plan: The deployment plan.
        :param options: The build options.
        :param profile: The hosting profile.
        :return: The files, in the order the profile gives them.
        """
        files: List[BundleFile] = []
        site_base: str = options.get_site_base()
        texts: Dict[str, str] = profile.hosting_files(plan.network_name, site_base)
        hosting_path: str
        hosting_text: str
        # Add each file that configures the web host.
        for hosting_path, hosting_text in texts.items():
            hosting_file: BundleFile = BundleFile(hosting_path, hosting_text)
            files.append(hosting_file)
        return files

    @staticmethod
    def add_private_steward(plan: DeploymentPlan, options: BundleOptions, profile: HostingProfile,
                            files: List[BundleFile]) -> List[str]:
        """
        Add the private steward HOCON to the files when the profile has one, and name the stale stewards to remove.

        A private steward is an operator-side Neuro-SAN configuration, not a browser asset. The file name of older
        nsdeploy releases is always removed; a site without a steward also loses a stale current one.

        :param plan: The deployment plan.
        :param options: The build options.
        :param profile: The hosting profile.
        :param files: The bundle files, extended in place.
        :return: The paths to remove from the bundle directory.
        """
        steward_path: str = f"{plan.network_name}_private_steward.hocon"
        removed_paths: List[str] = [BundleGenerator.LEGACY_STEWARD]
        site_base: str = ""
        steward_sites: Optional[Dict[str, str]] = None
        if profile.writes_private_steward():
            site_base = options.get_site_base()
            steward_sites = options.get_private_steward_sites()
            steward: str = build_private_steward_hocon(plan, site_base, steward_sites)
            steward_file: BundleFile = BundleFile(steward_path, steward)
            files.append(steward_file)
        else:
            removed_paths.insert(0, steward_path)
        return removed_paths

    @staticmethod
    def json_file(path: str, document: Any) -> BundleFile:
        """
        Make a JSON file of the bundle.

        :param path: The `/`-separated path relative to the bundle directory.
        :param document: The JSON document.
        :return: The file, indented by two spaces.
        """
        text: str = json.dumps(document, indent=2)
        return BundleFile(path, text)
