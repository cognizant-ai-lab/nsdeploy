from typing import Dict

from nsdeploy.theme import ThemeSpec


class ThemeCss:
    """
    Builds `theme.css`: the editable theme style plus the runtime's non-editable layout guards.

    `nsdeploy_service/themespec.py` uses this class to restyle a built bundle, so a restyle writes the same CSS as
    a build.
    """

    # The guards of a theme body that composes the runtime's surfaces in mount slots. They keep the app and the
    # CRUSE forms reachable in a composed layout and in an older theme's fixed shell.
    COMPOSED_GUARD: str = (
        "html,body{margin:0;min-width:0}"
        "body{min-height:100vh;overflow-y:auto!important;overflow-x:hidden}"
        "#app{box-sizing:border-box;max-width:100%}"
        "#app:not([data-ns-layout=\"composed\"]){min-width:min(620px,94vw)!important;"
        "height:clamp(560px,80vh,900px);min-height:560px!important;overflow:visible}"
        "#app[data-ns-layout=\"composed\"]{min-width:0!important;min-height:0!important;"
        "height:auto!important;overflow:visible!important}"
        "#app[data-ns-layout=\"composed\"] [data-ns-slot]{box-sizing:border-box;min-width:0}"
        "#app[data-ns-layout=\"composed\"] [data-ns-slot=\"chat\"]{min-height:480px}"
        ".ns-chat,.ns-agents,.ns-dev{min-width:0!important;min-height:0!important}"
        ".ns-chat{overflow:hidden!important}.ns-agents,.ns-dev{overflow:auto!important}"
        ".ns-msgs{min-height:0!important;overflow-y:auto!important;overflow-x:hidden!important}"
        ".ns-widget{box-sizing:border-box!important;max-width:100%!important}"
        ".ns-widget *{box-sizing:border-box}"
        ".ns-widget input,.ns-widget textarea,.ns-widget select{max-width:100%!important}"
        "@media(max-width:820px){#app:not([data-ns-layout=\"composed\"]){height:88vh!important}"
        "#app[data-ns-layout=\"composed\"] [data-ns-slot=\"chat\"]{min-height:68vh}}"
    )

    @staticmethod
    def build(theme: ThemeSpec) -> str:
        """
        Build the stylesheet of a theme.

        :param theme: The site theme.
        :return: The CSS text.
        """
        colors: Dict[str, str] = theme.colors
        root_vars: str = ThemeCss.root_vars(theme)
        if theme.body and 'data-ns-layout="fixed"' not in theme.body:
            return f"{root_vars}\n{theme.style}\n{ThemeCss.COMPOSED_GUARD}\n"
        return (f"{root_vars}\n{theme.style}\n"
                "html,body{margin:0;height:100%;overflow:hidden}\n"
                f"body{{font-family:var(--ns-font);background:radial-gradient(1200px 500px at 20% -10%,"
                f"{colors.get('bg_tint')} 0%,{colors.get('bg')} 60%)}}\n"
                "#app{height:100vh;overflow:hidden}\n")

    @staticmethod
    def root_vars(theme: ThemeSpec) -> str:
        """
        Build the `:root` rule that defines the theme's CSS custom properties.

        :param theme: The site theme.
        :return: The CSS rule.
        """
        c: Dict[str, str] = theme.colors
        return (f":root{{--ns-font:{theme.font};--ns-bg:{c.get('bg')};--ns-fg:{c.get('fg')};"
                f"--ns-muted:{c.get('muted')};--ns-border:{c.get('border')};--ns-primary:{c.get('primary')};"
                f"--ns-accent:{c.get('accent')};--ns-msgbg:{c.get('msgbg')};--ns-panelbg:{c.get('panelbg')};"
                f"--ns-user-bg:linear-gradient(135deg,{c.get('primary')},{c.get('accent')});"
                f"--ns-radius:{theme.radius}px;}}")
