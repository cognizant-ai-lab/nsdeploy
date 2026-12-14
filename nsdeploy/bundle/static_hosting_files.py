import re
from pathlib import Path
from typing import Dict
from typing import List
from urllib.parse import urlsplit


class StaticHostingFiles:
    """
    Builds the optional hosting files of a static bundle: `_headers`, `.htaccess` and `STATIC_HOSTING.md`.

    The bundle loads on a plain server without them. The headers are needed when another domain fetches the
    published agent files, and to keep the hard CSP boundary of the coded-tool worker.
    """

    WORKER_CSP: str = "default-src 'none'; script-src blob:; connect-src 'none'; worker-src 'none'"

    @staticmethod
    def build(network_name: str, site_base: str = "") -> Dict[str, str]:
        """
        Build the hosting files of a static bundle.

        :param network_name: The name of the deployed network.
        :param site_base: The public base URL of the bundle, or an empty string.
        :return: The file texts by path relative to the bundle directory.
        """
        prefix: str = urlsplit(site_base).path.rstrip("/")
        public_files: List[str] = StaticHostingFiles.public_files(network_name)
        return {
            "_headers": StaticHostingFiles.headers(prefix, public_files),
            ".htaccess": StaticHostingFiles.htaccess(public_files),
            "STATIC_HOSTING.md": StaticHostingFiles.instructions(prefix, public_files),
        }

    @staticmethod
    def public_files(network_name: str) -> List[str]:
        """
        List the public data files that other domains may fetch.

        :param network_name: The name of the deployed network.
        :return: The paths relative to the bundle directory.
        """
        return ["agent-manifest.json", f"{network_name}.network.json", "links.json", "agent-mcp.json",
                ".well-known/nsdeploy.json", ".well-known/nsdeploy-agent.json"]

    @staticmethod
    def headers(prefix: str, public_files: List[str]) -> str:
        """
        Build the `_headers` file that Netlify and compatible hosts read.

        :param prefix: The URL path of the bundle, without a trailing `/`.
        :param public_files: The public data files.
        :return: The file text.
        """
        text: str = ""
        path: str
        # Allow any origin to fetch each public data file.
        for path in public_files:
            text += f"{prefix}/{path}\n  Access-Control-Allow-Origin: *\n"
        text += f"{prefix}/runtime/sandbox-worker.js\n"
        return text + f"  Content-Security-Policy: {StaticHostingFiles.WORKER_CSP}\n"

    @staticmethod
    def htaccess(public_files: List[str]) -> str:
        """
        Build the `.htaccess` file that Apache reads when `mod_headers` and overrides are enabled.

        :param public_files: The public data files.
        :return: The file text.
        """
        names: List[str] = []
        path: str
        # Match each public data file by its escaped file name.
        for path in public_files:
            names.append(re.escape(Path(path).name))
        return ("<IfModule mod_headers.c>\n"
                '  <FilesMatch "^(' + "|".join(names) + ')$">\n'
                '    Header always set Access-Control-Allow-Origin "*"\n'
                "  </FilesMatch>\n"
                "  <Files \"sandbox-worker.js\">\n"
                f"    Header always set Content-Security-Policy \"{StaticHostingFiles.WORKER_CSP}\"\n"
                "  </Files>\n"
                "</IfModule>\n")

    @staticmethod
    def instructions(prefix: str, public_files: List[str]) -> str:
        """
        Build `STATIC_HOSTING.md`, the hosting instructions for the bundle's operator.

        :param prefix: The URL path of the bundle, without a trailing `/`.
        :param public_files: The public data files.
        :return: The file text.
        """
        file_list: str = ""
        path: str
        # List each public data file that needs the CORS header.
        for path in public_files:
            file_list += f"- `{prefix}/{path}`\n"
        return (
            "# Static nsDeploy bundle\n\n"
            f"Publish this directory at `{prefix or '/'}` on the application's origin. The site, browser runtime, "
            "and browser-local links require no application server.\n\n"
            "For cross-domain agent loading, configure only these public data files with "
            "`Access-Control-Allow-Origin: *`:\n\n" + file_list + "\n"
            "Action JavaScript and bridge pages do not need CORS: they load on their owning "
            "origin and exchange validated messages with callers. Do not apply these CORS "
            "headers to business endpoints. The included `_headers` file is used by "
            "Netlify and compatible hosts; Apache can use the included `.htaccess` when "
            "`mod_headers` and overrides are enabled. `_headers` paths are host-root-relative: "
            "merge them into the host's root configuration when deploying under a subpath; "
            "adjust the prefix if relocating the bundle. `.htaccess` stays beside the bundle.\n\n"
            "For same-origin actions, this origin must also serve the real application and its backend. "
            "Use explicit --action-page routes, --action-host-page when embedding the widget, "
            "or registered JavaScript modules. Build-time --action-site discovery can instead call "
            "existing public external forms/APIs that already allow CORS from this agent origin. "
            "Review discovered-actions.json; OPTIONS checks do not verify execution. External "
            "requests omit credentials. A themed agent page does not create business "
            "capabilities. The host must allow approved callers to frame action-bridge.html "
            "(CSP frame-ancestors / X-Frame-Options); a user-opened popup is the fallback. "
            "Writes require the owning-site popup confirmation. Authenticated iframe reads "
            "may be restricted by browser cookie policy; use top-level actions when needed.\n\n"
            "Serve `runtime/sandbox-worker.js` with:\n\n"
            f"    Content-Security-Policy: {StaticHostingFiles.WORKER_CSP}\n\n"
            "Real BYOK calls go directly from the browser to the router selected in settings, "
            "so that router must allow browser CORS. External MCP servers are also contacted "
            "directly and must allow browser CORS. Python tools and the public MCP facade are "
            "not included. Unresolved links are stored in this browser's local storage.\n"
        )
