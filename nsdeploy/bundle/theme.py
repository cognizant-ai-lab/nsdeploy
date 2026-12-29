"""
Tier-1 LLM-assisted theming (optional, opt-in).

Given a deployment plan's *identity* (name, description, sample queries, agent
roles), an LLM proposes a validated theme: palette tokens, font, radius,
brand/icon/tagline copy, an optional CRUSE welcome form, AND a creative, domain-fit
page layout (CSS + HTML). nsdeploy bakes that into the generated index.html + manifest.

The LLM's CSS/HTML is treated as untrusted: it is strictly sanitized here (allowlist
of presentational tags/attrs; no scripts/handlers/iframes; CSS stripped of
@import/expression/unsafe url()), nsdeploy owns the boot script and validates the
#app mount-slot contract, and on any problem (no key, network/LLM error, invalid or
unsafe output, missing mounts) we fall back to the default fixed template — the
keyless experience is unchanged. Results are cached + written to theme.json so builds
are reproducible and hand-overridable (see --theme-file).
"""
from __future__ import annotations

import hashlib
import html as _htmlmod
import json
import re
import urllib.request
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import field
from html.parser import HTMLParser
from http.client import HTTPResponse
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from nsdeploy.plan.deployment_plan import DeploymentPlan

PROMPT_VERSION: str = "13"
CACHE_DIR: Path = Path.home() / ".cache" / "nsdeploy" / "themes"
DEFAULT_THEME_MODEL: str = "gpt-5.6"

# ---- HTML/CSS sanitization for LLM-authored creative layouts -----------------
# Strict allowlist: the output can only ever contain these presentational tags +
# attributes. Anything else (scripts, event handlers, iframes, forms, svg, …) is
# dropped. The boot script and #app mount are injected by nsdeploy, never the LLM.
_ALLOWED_TAGS: Set[str] = {
    "div", "section", "header", "footer", "main", "aside", "nav", "article",
    "span", "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "strong", "em", "b", "i", "u", "small", "blockquote",
    "figure", "figcaption", "img", "style", "details", "summary",
}
# Tags whose entire contents are discarded (not just the wrapper).
_DROP_CONTENT_TAGS: Set[str] = {
    "script", "iframe", "object", "embed", "template", "noscript", "svg", "canvas",
    "audio", "video", "source", "head", "form", "select", "textarea", "button", "input",
    "link", "meta", "base", "math", "a",
}
_VOID_TAGS: Set[str] = {"br", "hr", "img"}
_GLOBAL_ATTRS: Set[str] = {"class", "id", "title", "role", "width", "height", "alt", "lang", "dir", "open"}
_MAX_HTML: int = 24000
_MAX_CSS: int = 24000


def _sanitize_css(css: str) -> str:
    """Strip the only CSS constructs that can do harm: @import, expression(),
    behaviors/bindings, javascript:/vbscript: URLs, and url() to unsafe schemes."""
    if not isinstance(css, str):
        return ""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)            # comments (can hide tricks)
    css = re.sub(r"@import[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"@charset[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"expression\s*\(", "(", css, flags=re.I)
    css = re.sub(r"-moz-binding[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"behavior\s*:[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"(javascript|vbscript)\s*:", "", css, flags=re.I)

    def _url(m: re.Match[str]) -> str:
        group: str = m.group(1)
        stripped: str = group.strip()
        inner: str = stripped.strip("\"'")
        ok: bool = (inner.startswith("data:image/") or inner.startswith("https://") or
                    inner.startswith("/assets/") or inner.startswith("./assets/") or
                    inner.startswith("assets/") or inner == "" or inner.lower() == "none")
        return f"url({m.group(1)})" if ok else "none"

    css = re.sub(r"url\(([^)]*)\)", _url, css, flags=re.I)
    return css[:_MAX_CSS]


class _HtmlSanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self.skip: int = 0          # >0 while inside a drop-content tag
        self.skip_tag: str = ""
        self.in_style: int = 0
        self.app_seen: bool = False  # preserve the first #app mount; strip duplicate ids

    def _attrs(self, attrs: List[Tuple[str, Optional[str]]]) -> str:
        parts: List[str] = []
        name: str
        val: Optional[str]
        raw_name: str = ""
        unescaped: str = ""
        trimmed: str = ""
        for name, val in attrs:
            raw_name = name or ""
            name = raw_name.lower()
            val = val or ""
            if name.startswith("on"):
                continue
            if name == "id" and val == "app" and self.app_seen:
                continue
            if name == "style":
                css: str = _sanitize_css(val)
                if css.strip():
                    parts.append(f' style="{_htmlmod.escape(css, quote=True)}"')
            elif name == "src":  # img only; allow inline data images or https
                unescaped = _htmlmod.unescape(val)
                trimmed = unescaped.strip()
                v: str = trimmed.lower()
                if v.startswith("data:image/") or v.startswith("https://"):
                    parts.append(f' src="{_htmlmod.escape(val, quote=True)}"')
            elif name in _GLOBAL_ATTRS or name.startswith("aria-") or name.startswith("data-"):
                parts.append(f' {name}="{_htmlmod.escape(val, quote=True)}"')
        return "".join(parts)

    def _is_app(self, attrs: List[Tuple[str, Optional[str]]]) -> bool:
        return not self.app_seen and any((n or "").lower() == "id" and (v or "") == "app" for n, v in attrs)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if self.skip:
            if tag == self.skip_tag:
                self.skip += 1
            return
        if tag in _DROP_CONTENT_TAGS:
            self.skip, self.skip_tag = 1, tag
        elif tag == "style":
            self.in_style += 1
            self.out.append("<style>")
        elif tag in _ALLOWED_TAGS:
            # Preserve the first #app and its sanitized children. New composed themes
            # place empty runtime slots inside it; legacy themes still emit an empty
            # #app and are populated with the fixed shell by the runtime.
            is_app: bool = self._is_app(attrs)
            attr_text: str = self._attrs(attrs)
            if is_app:
                self.out.append("<" + tag + attr_text + ">")
                self.app_seen = True
                return
            self.out.append("<" + tag + attr_text + (" />" if tag in _VOID_TAGS else ">"))

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if self.skip:
            return
        is_app: bool = self._is_app(attrs)
        attr_text: str = ""
        if is_app:
            attr_text = self._attrs(attrs)
            self.out.append("<" + tag + attr_text + "></" + tag + ">")
            self.app_seen = True
        elif tag in _ALLOWED_TAGS and tag != "style":
            attr_text = self._attrs(attrs)
            self.out.append("<" + tag + attr_text + " />")

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
                if self.skip == 0:
                    self.skip_tag = ""
            return
        if tag == "style" and self.in_style:
            self.in_style -= 1
            self.out.append("</style>")
        elif tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            self.out.append("</" + tag + ">")

    def handle_data(self, data: str) -> None:
        cleaned: str = ""
        if self.in_style:
            cleaned = _sanitize_css(data)
            self.out.append(cleaned)
        elif not self.skip:
            cleaned = _htmlmod.escape(data, quote=False)
            self.out.append(cleaned)


def _sanitize_html(s: str) -> str:
    if not isinstance(s, str):
        return ""
    p: _HtmlSanitizer = _HtmlSanitizer()
    p.feed(s[:_MAX_HTML * 2])
    p.close()
    joined: str = "".join(p.out)
    return joined[:_MAX_HTML]


def _valid_composed_layout(body: str) -> bool:
    """A composed theme is usable only when every runtime surface has one target."""
    if 'data-ns-layout="composed"' not in body:
        return True
    required: bool = all(body.count(f'data-ns-slot="{slot}"') == 1 for slot in ("header", "chat", "agents"))
    # Settings remains optional here so prompt-v12 cached/editable themes stay
    # valid; prompt v13 requires exactly one. Prompt v10 briefly emitted activity.
    return (required
            and body.count('data-ns-slot="settings"') <= 1
            and body.count('data-ns-slot="activity"') <= 1)


# A validated color: #hex, rgb()/hsl(), or a bare CSS keyword. Nothing else.
_COLOR_RE: re.Pattern[str] = re.compile(r"^(#[0-9a-fA-F]{3,8}|(rgb|hsl)a?\([0-9.,%\s/]+\)|[a-zA-Z]+)$")

# The default look (== today's generated page). Used keyless and as the fail-open.
DEFAULT_COLORS: Dict[str, str] = {
    "primary": "#0ea5e9", "accent": "#14b8a6", "bg": "#eef7ff", "bg_tint": "#d8f1ff",
    "fg": "#0f2a43", "muted": "#5b7a97", "border": "#cfe6fb", "msgbg": "#e0f2fe",
    "panelbg": "#f7fcff",
}
DEFAULT_FONT: str = '"Segoe UI", system-ui, sans-serif'


@dataclass
class ThemeSpec:  # pylint: disable=too-many-instance-attributes
    """
    A sanitized site theme: identity, palette, typography and an optional LLM-authored layout.
    """
    brand: str = ""
    icon: str = ""
    tagline: str = ""
    hero: str = ""
    font: str = DEFAULT_FONT
    radius: int = 16
    colors: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COLORS))
    welcome: Optional[Dict[str, Any]] = None
    # Optional LLM-authored creative layout (sanitized). When `body` is set (and
    # contains the #app mount), the generator uses it instead of the fixed template.
    style: str = ""
    body: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """
        Return the theme as a plain dictionary.

        :return: The theme fields as JSON-serializable data.
        """
        return asdict(self)

    @classmethod
    # pylint: disable-next=too-many-locals
    def coerce(cls, data: Dict[str, Any]) -> "ThemeSpec":
        """Build a ThemeSpec from untrusted data, validating/sanitizing every field
        and falling back to defaults for anything missing or invalid."""
        spec: ThemeSpec = cls()
        if not isinstance(data, dict):
            return spec
        brand_value: Any = data.get("brand")
        spec.brand = _clean_text(brand_value, 60)
        icon_value: Any = data.get("icon")
        spec.icon = _clean_text(icon_value, 8)
        tagline_value: Any = data.get("tagline")
        spec.tagline = _clean_text(tagline_value, 120)
        hero_value: Any = data.get("hero")
        spec.hero = _clean_text(hero_value, 280)
        font_value: Any = data.get("font")
        spec.font = _clean_font(font_value)
        radius_value: Any = data.get("radius")
        spec.radius = _clean_radius(radius_value)
        colors: Dict[str, str] = dict(DEFAULT_COLORS)
        key: Any
        val: Any
        colors_value: Any = data.get("colors")
        color_map: Dict[str, Any] = colors_value or {}
        for key, val in color_map.items():
            if key in DEFAULT_COLORS and isinstance(val, str) and _COLOR_RE.match(val.strip()):
                colors[key] = val.strip()
        spec.colors = colors
        welcome_value: Any = data.get("welcome")
        spec.welcome = _clean_welcome(welcome_value)
        # Creative layout (sanitized). Keep it only if the body still has the #app
        # mount after sanitizing — otherwise the layout would be unusable, so we drop
        # it and fall back to the fixed template.
        body_value: Any = data.get("body")
        body_text: str = body_value or ""
        body: str = _sanitize_html(body_text)
        style_value: Any = None
        style_text: str = ""
        if ('id="app"' in body or "id='app'" in body) and _valid_composed_layout(body):
            spec.body = body
            style_value = data.get("style")
            style_text = style_value or ""
            spec.style = _sanitize_css(style_text)
        return spec


def _clean_text(val: Any, limit: int) -> str:
    if not isinstance(val, str):
        return ""
    # strip control chars; collapse whitespace; cap length (escaped later at render)
    replaced: str = re.sub(r"[\x00-\x1f\x7f]", " ", val)
    out: str = replaced.strip()
    collapsed: str = re.sub(r"\s+", " ", out)
    return collapsed[:limit]


def _clean_font(val: Any) -> str:
    if not isinstance(val, str):
        return DEFAULT_FONT
    filtered: str = re.sub(r"[^A-Za-z0-9 ,\"'\-]", "", val)
    trimmed: str = filtered.strip()
    out: str = trimmed[:120]
    if not out:
        return DEFAULT_FONT
    if not re.search(r"(serif|sans-serif|monospace|system-ui)\s*$", out):
        out += ", system-ui, sans-serif"
    return out


def _clean_radius(val: Any) -> int:
    number: float = 0.0
    whole: int = 0
    capped: int = 0
    try:
        number = float(val)
        whole = int(number)
        capped = min(28, whole)
        return max(0, capped)
    except (TypeError, ValueError):
        return 16


def _clean_welcome(val: Any) -> Optional[Dict[str, Any]]:
    """Keep a welcome block only if it carries a renderable widget (the runtime
    renders/escapes it safely; here we just gate the shape)."""
    if not isinstance(val, dict):
        return None
    widget: Any = val.get("widget")
    if not isinstance(widget, dict) or not (widget.get("schema") or widget.get("kind")):
        return None
    out: Dict[str, Any] = {"widget": widget}
    message: Any = val.get("message")
    if isinstance(message, str):
        out["message"] = _clean_text(val["message"], 280)
    return out


def _identity(plan: DeploymentPlan) -> Dict[str, Any]:
    """The design-relevant facts we send to the LLM (no secrets / sly_data)."""
    meta: Dict[str, Any] = plan.metadata()
    front_fn: Dict[str, Any] = plan.front_man_function()
    fn_description: Any = front_fn.get("description")
    description: str = fn_description or meta.get("description") or ""
    stripped_description: str = description.strip()
    queries_value: Any = meta.get("sample_queries")
    queries: List[Any] = queries_value or []
    return {
        "network": plan.network_name,
        "description": stripped_description[:600],
        "sample_queries": queries[:4],
        "agents": [{"name": a.get("name"), "role": (a.get("function", {}).get("description") or "").strip()[:160],
                    "tags": (a.get("metadata", {}) or {}).get("tags")} for a in plan.agents][:12],
    }


_WELCOME_SHAPE: str = """\
{"message":"...","widget":{"title":"...","icon":"📝","schema":{"type":"object",\
"properties":{"field":{"type":"string","title":"...","description":"..."}},\
"required":["field"]},"submitLabel":"..."}}\
"""

_SYSTEM_PROMPT: str = f"""\
You are a world-class web/brand designer. Design a STRIKING, one-of-a-kind landing \
page for this agent network — its layout, typography, color and mood must feel \
unmistakably of its domain (a sports assistant electric and bold; a recipe app warm \
and editorial; a banking tool precise fintech; a travel app expansive and scenic).
Commit to ONE confident layout ARCHETYPE and execute it fully. Do NOT default to the \
safe shell of 'a brand/logo bar on top, a tagline under it, then a panel' — that \
predictable, recolored-template look is exactly what to avoid. Choose an archetype \
that fits the domain and build it for real, e.g.: a SPLIT-SCREEN (bold art/type on \
one half, the assistant on the other); a FULL-BLEED hero or photo-gradient with the \
assistant as a floating console card; an EDITORIAL/magazine spread with columns, \
rules and pull-quotes; a BENTO/dashboard of feature tiles around the assistant; a \
left- or right-RAIL identity strip; or a domain motif (boarding pass, menu card, \
scoreboard, dossier, receipt). Use asymmetry, layered gradients, large display type, \
CSS-only decorative shapes/patterns, section dividers and a footer so it feels truly \
DESIGNED, not merely themed — and visibly different from any other network.

Reply in EXACTLY this format, with these three markers and nothing else \
(no prose, no code fences):
===META=== (STRICT, valid JSON on ONE line — inside every text value avoid the " \
character and never use a raw line break; use plain words or single quotes instead)
{{a JSON object: "brand"(<=5 words), "icon"(one emoji), "tagline"(<=10 words), \
"hero"(one sentence), "font"(a web-safe CSS font stack), "radius"(int 6-28), \
"colors":{{"primary","accent","bg","bg_tint","fg","muted","border","msgbg","panelbg"}} as #hex, \
and optionally "welcome":{_WELCOME_SHAPE} collecting the USER'S OWN intake details}}
The welcome form is an OPTIONAL starting point. Users can ignore it and type their \
request, or supplement/correct submitted information through chat. You may make \
these equally valid paths clear in the welcome message, nearby helper copy, or \
visual treatment (for example: Use the form, or tell us what you need below. You can \
add details in chat anytime.). Do not imply that unsent form drafts have been received. \
Keep the welcome widget available and the chat input easy to discover.
===STYLE===
a COMPLETE CSS stylesheet for the page — backgrounds/gradients, layout (grid/flex), \
the hero, typography, decorative effects, responsiveness. BOLDLY restyle the \
assistant itself so it reads as part of your design: .ns-header, .ns-title, .ns-chat, \
.ns-msgs, .ns-msg, .ns-msg.user, .ns-msg.user.ns-steering-message, .ns-inputbar, \
.ns-inputbar[data-turn-active='true'], .ns-input, .ns-send, .ns-send-steering, .ns-agents, .ns-turn-status, \
.ns-turn-status-spinner, .ns-turn-status-text, .ns-graph, .ns-log, \
.ns-settings, .ns-settings summary, .ns-settings-body, .ns-widget, .ns-w-btn, \
.ns-presentation, .ns-rich. CRUSE responses may contain \
formatted reports, comparison tables, charts, visual HTML or optional forms; allow \
these varied response surfaces to read clearly in the assistant area. \
Give surfaces your borders/shadows/fills, bubbles their shape, \
and buttons your accent. The runtime owns the INTERNAL behavior of every .ns-* \
component: do not set display, position, grid placement, width, height, min-height, \
or overflow on .ns-* classes. Control placement and sizing with your own wrappers and \
the [data-ns-slot] elements instead. Never apply pill-like styling to the whole \
.ns-dev, .ns-agents, .ns-graph, or .ns-log container. The assistant supplies its own \
compact brand bar and Developer toggle, so do not add a duplicate logo/name nav bar. \
Lead with domain atmosphere and let .ns-header blend into it. CSS ONLY — \
gradients/shapes/shadows/emoji; NO @import, NO \
url() except data: or https: images.
===BODY===
the HTML body contents. Include exactly one composed runtime root with these FOUR \
empty mount slots, each exactly once:
<div id="app" data-ns-layout="composed">
  <div data-ns-slot="header"></div>
  <main data-ns-slot="chat"></main>
  <aside data-ns-slot="agents"></aside>
  <div data-ns-slot="settings"></div>
</div>
This is a placement contract, NOT a required shape: add your own wrappers inside \
#app, position the four slots anywhere, and choose the relationship that \
best fits the domain. The chat is the primary work surface and must remain comfortably \
usable (roughly 360px minimum width and 480px minimum height). The agents slot may be \
an inline rail, a panel below the chat, a floating overlay, or a native CSS-styled \
<details><summary>Agents working</summary>...slot...</details> pull-out. The settings \
slot contains the BYOK/model/router controls. YOU choose where and how it appears: \
a quiet footer panel, a utility rail, or preferably a native disclosure such as \
<details class='model-settings'><summary aria-label='Model settings'>⚙</summary>\
<div data-ns-slot='settings'></div></details>. Put the empty settings slot inside \
that wrapper; do not create settings fields yourself. Make the control discoverable \
but secondary to chat. The runtime automatically opens it when an API key is required. \
The runtime \
shows one transient .ns-turn-status line inside the chat while agents work, then removes \
it when the final answer appears. Style that line, its .ns-turn-status-spinner, and its \
.ns-turn-status-text as part of the conversation rather than as a separate activity log. \
The line's data-status-type attribute identifies turn.started, agent.*, and tool.* updates \
if their visual treatments should differ, including turn.steering.* when the user adds guidance. \
While a turn runs, the chat input remains available for steering: .ns-inputbar gets \
data-turn-active='true' and .ns-steering-active, the send button gets .ns-send-steering, \
and accepted guidance appears as .ns-msg.user.ns-steering-message with \
data-input-kind='steering'. Style these states so adding an update feels available but does \
not compete with the main conversation. On narrow \
screens, stack the surfaces or collapse the agents slot so the page never scrolls \
sideways. Do not force overflow:hidden on html, body, #app, the chat slot, or the \
agents slot; page scrolling and CRUSE forms must remain reachable. Keep every slot \
EMPTY and do not nest one slot inside another. Do not build chat messages, inputs, \
agent cards, settings fields, or developer \
tools yourself — the runtime inserts them. Use your own class names for wrappers; \
names beginning with ns- belong to the runtime. Plain presentational HTML only: \
NO <script>, NO on* handlers, NO <iframe>/<form>/<svg>.

AESTHETICS — honor these so the result is tasteful and READABLE, never garish:
- Harmony: choose ONE coherent palette (analogous or a single complementary pair) \
plus neutrals. Pick colors that genuinely look good TOGETHER; avoid clashing, \
vibrating combos (e.g. saturated red beside saturated green/blue).
- Restraint: keep page "bg" and the chat surfaces "msgbg"/"panelbg" calm and \
low-saturation (near-white or a deep neutral) — use your vivid "primary"/"accent" \
as ACCENTS (buttons, hero, borders, the user-bubble gradient), NOT as large fills \
behind reading text. Do NOT flood the conversation/message area with a saturated \
color; the chat must read like a calm document, with the brand color as trim.
- Contrast/readability: body text must hit WCAG AA (~4.5:1) against whatever sits \
behind it. Ensure "fg" on "bg", on "msgbg" and on "panelbg" are all clearly \
legible; "muted" stays readable too; any text you place on "primary"/"accent" \
must contrast with it. If unsure, make backgrounds lighter/darker until text is \
comfortable to read.
Rules: self-contained (no external fonts/scripts/images); the body MUST contain \
exactly one #app with data-ns-layout="composed" and exactly one empty header, chat, \
agents, and settings slot inside it.\
"""


def _extract_json(content: str) -> Dict[str, Any]:
    text: str = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start: int
        end: int
        start = text.find("{")
        end = text.rfind("}")
        if end > start >= 0:
            return json.loads(text[start:end + 1])
        raise


def _salvage_meta(text: str) -> Dict[str, Any]:
    """Best-effort recovery of the META fields when it isn't valid JSON (e.g. the LLM
    left an unescaped quote in a string). Pulls out the palette and identity by regex
    so a malformed META still yields a usable theme instead of dropping to the default
    template — the STYLE/BODY sections (raw text) are unaffected. The optional welcome
    form is skipped (it's the most likely thing to be malformed)."""
    data: Dict[str, Any] = {}
    cm: Optional[re.Match[str]] = re.search(r'"colors"\s*:\s*\{([^{}]*)\}', text, re.S)
    colors_text: str = ""
    pairs: List[Tuple[str, str]] = []
    if cm:
        colors_text = cm.group(1)
        pairs = re.findall(r'"([a-z_]+)"\s*:\s*"(#[0-9a-fA-F]{3,8})"', colors_text)
        # pylint: disable-next=unnecessary-comprehension  # kept to preserve behavior
        cols: Dict[str, str] = {k: v for k, v in pairs}
        if cols:
            data["colors"] = cols
    key: str
    for key in ("brand", "icon", "tagline", "hero", "font"):
        m: Optional[re.Match[str]] = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
        if m:
            try:
                data[key] = json.loads(f'"{m.group(1)}"')
            except json.JSONDecodeError:
                data[key] = m.group(1)
    rm: Optional[re.Match[str]] = re.search(r'"radius"\s*:\s*(\d+)', text)
    radius_text: str = ""
    if rm:
        radius_text = rm.group(1)
        data["radius"] = int(radius_text)
    return data


def _lenient_meta(text: str) -> Dict[str, Any]:
    """Parse the META JSON, tolerating the usual LLM slips: code fences, trailing
    commas, and finally an unescaped quote/line break — in which case we salvage the
    known fields by regex rather than failing the whole theme."""
    raw_text: str = text or ""
    text = raw_text.strip()
    unfenced: str = ""
    if text.startswith("```"):
        unfenced = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
        text = unfenced.strip()
    start: int
    end: int
    start = text.find("{")
    end = text.rfind("}")
    candidate: str = text[start:end + 1] if end > start >= 0 else text
    without_commas: str = re.sub(r",\s*([}\]])", r"\1", candidate)
    attempt: str
    for attempt in (candidate, without_commas):
        try:
            d: Any = json.loads(attempt)
            if isinstance(d, dict):
                return d
        except json.JSONDecodeError:
            pass
    salvaged: Dict[str, Any] = _salvage_meta(candidate)
    print(f"   …theme: META JSON was malformed; salvaged {len(salvaged)} field(s) by regex "
          f"(palette/identity kept, design preserved)", flush=True)
    return salvaged


def _parse_sections(content: str) -> Dict[str, Any]:
    """Parse the marker-delimited reply (===META===/===STYLE===/===BODY===). The big
    CSS/HTML blobs are raw text — no JSON escaping needed, so even small models stay
    valid. Falls back to plain-JSON parsing when no markers are present."""
    if "===META===" not in content:
        return _extract_json(content)
    parts: List[str] = re.split(r"===\s*(META|STYLE|BODY)\s*===", content)
    sections: Dict[str, str] = {}
    i: int
    part_count: int = len(parts)
    for i in range(1, part_count - 1, 2):
        sections[parts[i].upper()] = parts[i + 1]
    meta_text: str = sections.get("META", "{}")
    data: Dict[str, Any] = _lenient_meta(meta_text)
    if not isinstance(data, dict):
        data = {}
    style_text: str = sections.get("STYLE", "")
    stripped_style: str = style_text.strip()
    if stripped_style:
        data["style"] = sections["STYLE"].strip()
    body_text: str = sections.get("BODY", "")
    stripped_body: str = body_text.strip()
    if stripped_body:
        data["body"] = sections["BODY"].strip()
    return data


def _chat(upstream: str, api_key: str, model: str, system: str, user: str) -> str:
    payload: Dict[str, Any] = {
        "model": model, "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if not re.match(r"^gpt-5(?:[.-]|$)", model, flags=re.I):
        payload["temperature"] = 0.2
    payload_json: str = json.dumps(payload)
    body: bytes = payload_json.encode("utf-8")
    req: urllib.request.Request = urllib.request.Request(
        f"{upstream.rstrip('/')}/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    resp: HTTPResponse
    raw: bytes = b""
    decoded: str = ""
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = resp.read()
        decoded = raw.decode("utf-8")
        data: Dict[str, Any] = json.loads(decoded)
    return data["choices"][0]["message"]["content"]


def load_theme_file(path: Path) -> ThemeSpec:
    """Load + validate a pinned theme.json (no LLM, no key)."""
    theme_path: Path = Path(path)
    text: str = theme_path.read_text(encoding="utf-8")
    data: Any = json.loads(text)
    spec: ThemeSpec = ThemeSpec.coerce(data)
    return spec


# pylint: disable-next=too-many-arguments,too-many-locals  # keyword-only options
def propose_theme(plan: DeploymentPlan, *, model: str, api_key: str, upstream: str, refresh: bool = False,
                  theme_prompt: Optional[str] = None) -> ThemeSpec:
    """Ask the LLM for a theme (cached). Falls back to the default on any failure."""
    ident: Dict[str, Any] = _identity(plan)
    prompt_text: str = theme_prompt or ""
    extra_instructions: str = prompt_text.strip()
    cache_identity: List[Any] = [ident, model, PROMPT_VERSION]
    if extra_instructions:
        cache_identity.append(extra_instructions)
    identity_json: str = json.dumps(cache_identity, sort_keys=True)
    identity_bytes: bytes = identity_json.encode()
    hasher: Any = hashlib.sha256(identity_bytes)
    full_digest: str = hasher.hexdigest()
    digest: str = full_digest[:16]
    cache_path: Path = CACHE_DIR / f"{digest}.json"
    if not refresh and cache_path.exists():
        cached_text: str = ""
        cached_data: Any = None
        try:
            cached_text = cache_path.read_text(encoding="utf-8")
            cached_data = json.loads(cached_text)
            return ThemeSpec.coerce(cached_data)
        except Exception:  # pylint: disable=broad-exception-caught; a bad cache entry is regenerated
            pass
    reply: str = ""
    sections: Dict[str, Any] = {}
    try:
        user_prompt: str = json.dumps(ident)
        if extra_instructions:
            user_prompt += "\n\nAdditional theme instructions from the deployer:\n" + extra_instructions
        reply = _chat(upstream, api_key, model, _SYSTEM_PROMPT, user_prompt)
        sections = _parse_sections(reply)
        spec: ThemeSpec = ThemeSpec.coerce(sections)
        # ThemeSpec also loads older editable prompt-v12 layouts, where settings
        # lived under chat. Fresh prompt-v13 output must honor the new placement
        # contract so a generator omission cannot silently remove that choice.
        if spec.body and spec.body.count('data-ns-slot="settings"') != 1:
            print("   …theme: generated layout omitted the settings mount; using the default layout",
                  flush=True)
            spec.body = ""
            spec.style = ""
    except Exception as exc:  # pylint: disable=broad-exception-caught; any LLM failure uses the default look
        print(f"   …theme: LLM step failed ({str(exc)[:80]}); using the default look", flush=True)
        return ThemeSpec()
    spec_dict: Dict[str, Any] = {}
    spec_json: str = ""
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        spec_dict = spec.to_dict()
        spec_json = json.dumps(spec_dict, indent=2)
        cache_path.write_text(spec_json, encoding="utf-8")
    except OSError:
        pass
    return spec
