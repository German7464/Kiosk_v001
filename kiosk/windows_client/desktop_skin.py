import re

from kiosk.features.api.pages import STYLE
from kiosk.updates.page_install import refresh_pages
from kiosk.updates.storage import UpdateError


COLORS = ("button", "button-end", "on-button", "accent", "link", "focus", "background", "background-end")


def appearance_css(style):
    values = {}
    if not isinstance(style, bytes) or len(style) > 256 * 1024:
        return ""
    text = style.decode("utf-8", "replace")
    if not re.search(r"--axis-desktop-contract\s*:\s*1\s*;", text):
        return ""
    for key, value in re.findall(r"--axis-desktop-([a-z-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", text):
        if key in COLORS:
            values[key] = value
    return ":root{" + "".join(f"--theme-{key}:{value};" for key, value in values.items()) + "}" if values else ""


def presentation_css(desktop):
    try:
        if desktop.site:
            pages = desktop.site.app.extensions["display_pages"]
            refresh_pages(desktop.site.installation, pages)
            return appearance_css(pages.controls[pages.active])
        if desktop.display and desktop.display.snapshot:
            return appearance_css(desktop.display.snapshot.page(STYLE))
    except (OSError, ValueError, UpdateError, KeyError):
        pass
    return ""
