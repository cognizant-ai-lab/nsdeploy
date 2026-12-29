from pathlib import Path
from typing import List
from typing import Optional

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.bundle.tree_files import TreeFiles
from nsdeploy.bundle.site_source import DEFAULT_SITE_JS


class SiteSourceFiles:
    """
    Builds the files that the editable site source gives a bundle: the copy of `assets/` and `site.js`.

    The site source is only read. Its theme files are read elsewhere into the `ThemeSpec` of the build options.
    """

    @staticmethod
    def build(site_source_dir: Optional[Path]) -> List[BundleFile]:
        """
        Build the asset copies and `site.js`.

        :param site_source_dir: The editable site source, or None.
        :return: Every file below `assets/`, following symbolic links, then `site.js`, which is the default script
            without a site source.
        :raises FileNotFoundError: If a symbolic link in the asset tree points at nothing.
        :raises ValueError: If a linked directory of the asset tree contains itself.
        :raises OSError: If a directory or file of the asset tree, or `site.js`, cannot be read.
        """
        files: List[BundleFile] = []
        site_js: str = DEFAULT_SITE_JS
        if site_source_dir:
            assets: Path = site_source_dir / "assets"
            if assets.is_dir():
                asset_files: List[BundleFile] = TreeFiles.build(assets, "assets/")
                files.extend(asset_files)
            site_js_path: Path = site_source_dir / "site.js"
            if site_js_path.is_file():
                site_js = site_js_path.read_text(encoding="utf-8")
        site_file: BundleFile = BundleFile("site.js", site_js)
        files.append(site_file)
        return files
