import html

from nsdeploy.bundle.hosting_profile import HostingProfile
from nsdeploy.theme import ThemeSpec


class PageBuilder:
    """
    Builds `index.html`, the page that boots the browser runtime.

    The hosting profile gives the boot script and the paths of the files that the page loads.
    """

    META: str = ('<meta charset="utf-8" />\n'
                 '  <meta name="viewport" content="width=device-width, initial-scale=1" />')

    @staticmethod
    def build(theme: ThemeSpec, brand_display: str, profile: HostingProfile) -> str:
        """
        Build the page of a site.

        :param theme: The site theme. Its body, when set, replaces the default app mount.
        :param brand_display: The brand shown in the page title.
        :param profile: The hosting profile, which gives the boot script and the file paths.
        :return: The HTML text.
        """
        title: str = html.escape(brand_display)
        if theme.body:
            return PageBuilder.document(title, theme.body, profile)
        # The default fixed template, for a site without a creative layout.
        return PageBuilder.document(title, f'<div id="app">Loading {title}...</div>', profile)

    @staticmethod
    def document(title: str, body: str, profile: HostingProfile) -> str:
        """
        Wrap a page body in the HTML shell with the theme stylesheet and the boot script.

        :param title: The HTML-escaped page title.
        :param body: The HTML of the page body.
        :param profile: The hosting profile, which gives the boot script and the file paths.
        :return: The HTML text.
        """
        boot: str = profile.boot_script()
        theme_href: str = profile.site_path("theme.css")
        return (f"<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  {PageBuilder.META}\n  <title>{title}</title>\n"
                f"  <link rel=\"stylesheet\" href=\"{theme_href}\" />\n"
                f"</head>\n<body>\n{body}\n  {boot}\n</body>\n</html>\n")
