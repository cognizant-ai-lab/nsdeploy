from pathlib import Path
from typing import Iterator
from typing import List
from typing import Optional

from nsdeploy.bundle.bundle_file import BundleFile
from nsdeploy.site_source import DEFAULT_SITE_JS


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
        :return: Every file below `assets/`, then `site.js`, which is the default script without a site source.
        """
        files: List[BundleFile] = []
        site_js: str = DEFAULT_SITE_JS
        if site_source_dir:
            assets: Path = site_source_dir / "assets"
            if assets.is_dir():
                asset_tree: Iterator[Path] = assets.rglob("*")
                sorted_paths: List[Path] = sorted(asset_tree)
                path: Path
                # Copy each regular file of the asset tree.
                for path in sorted_paths:
                    if path.is_file():
                        relative_path: Path = path.relative_to(assets)
                        relative: str = relative_path.as_posix()
                        asset_bytes: bytes = path.read_bytes()
                        asset_file: BundleFile = BundleFile("assets/" + relative, asset_bytes)
                        files.append(asset_file)
            site_js_path: Path = site_source_dir / "site.js"
            if site_js_path.is_file():
                site_js = site_js_path.read_text(encoding="utf-8")
        site_file: BundleFile = BundleFile("site.js", site_js)
        files.append(site_file)
        return files
