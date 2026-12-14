import html

from nsdeploy.theme import ThemeSpec


class PageBuilder:
    """
    Builds `index.html`, the page that boots the browser runtime.

    A served site loads the runtime and the site files from the site root. A static bundle loads them relative to
    the page, so the bundle can be published under any path.
    """

    BOOT: str = """<script type="module">
    import { boot } from "/runtime/index.js";
    boot("#app").then(async (runtime) => {
      try {
        const site = await import("/site.js");
        await site.customize?.({ root: document.querySelector("#app"), runtime });
      } catch (e) {
        console.error("Site customization error", e);
      }
    }).catch((e) => {
      const a = document.querySelector("#app"); if (a) a.textContent = "Boot error: " + e.message;
      console.error(e);
    });
  </script>"""
    STATIC_BOOT: str = """<script type="module">
    import { boot } from "./runtime/index.js";
    const siteBase = new URL("./", window.location.href).href;
    boot("#app", {
      originUrl: siteBase,
      sandboxWorkerUrl: new URL("runtime/sandbox-worker.js", siteBase).href,
    }).then(async (runtime) => {
      try {
        const site = await import("./site.js");
        await site.customize?.({ root: document.querySelector("#app"), runtime });
      } catch (e) {
        console.error("Site customization error", e);
      }
    }).catch((e) => {
      const a = document.querySelector("#app"); if (a) a.textContent = "Boot error: " + e.message;
      console.error(e);
    });
  </script>"""
    META: str = ('<meta charset="utf-8" />\n'
                 '  <meta name="viewport" content="width=device-width, initial-scale=1" />')

    @staticmethod
    def index_html(theme: ThemeSpec, brand_display: str, static_bundle: bool = False) -> str:
        """
        Build the page of a site.

        :param theme: The site theme. Its body, when set, replaces the default app mount.
        :param brand_display: The brand shown in the page title.
        :param static_bundle: Whether the page loads its files relative to itself.
        :return: The HTML text.
        """
        title: str = html.escape(brand_display)
        if theme.body:
            return PageBuilder.document(title, theme.body, static_bundle=static_bundle)
        # The default fixed template, for a site without a creative layout.
        return PageBuilder.document(title, f'<div id="app">Loading {title}...</div>', static_bundle=static_bundle)

    @staticmethod
    def document(title: str, body: str, static_bundle: bool = False) -> str:
        """
        Wrap a page body in the HTML shell with the theme stylesheet and the boot script.

        :param title: The HTML-escaped page title.
        :param body: The HTML of the page body.
        :param static_bundle: Whether the page loads its files relative to itself.
        :return: The HTML text.
        """
        boot: str = PageBuilder.STATIC_BOOT if static_bundle else PageBuilder.BOOT
        theme_href: str = "./theme.css" if static_bundle else "/theme.css"
        return (f"<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  {PageBuilder.META}\n  <title>{title}</title>\n"
                f"  <link rel=\"stylesheet\" href=\"{theme_href}\" />\n"
                f"</head>\n<body>\n{body}\n  {boot}\n</body>\n</html>\n")
