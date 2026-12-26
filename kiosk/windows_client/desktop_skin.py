import re

from kiosk.core.diagnostic_training import DESKTOP_STEPS
from kiosk.features.api.pages import STYLE
from kiosk.updates.page_install import refresh_pages
from kiosk.updates.storage import UpdateError


COLORS = ("button", "button-end", "on-button", "accent", "link", "focus", "background", "background-end")


def appearance_css(style):
    values = {}
    if not isinstance(style, bytes) or len(style) > 256 * 1024:
        return ""
    text = style.decode("utf-8", "replace")
    if re.findall(r"--axis-desktop-contract\s*:\s*([^;\s]+)\s*;", text) != ["1"]:
        return ""
    for key, value in re.findall(r"--axis-desktop-([a-z-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", text):
        if key in COLORS:
            values["theme-" + key] = value
    for size in re.findall(r"--axis-desktop-radius\s*:\s*([0-9]{1,2})px\s*;", text):
        if 2 <= int(size) <= 24:
            values["axis-desktop-radius"] = size + "px"
    width = re.search(r"--axis-desktop-width\s*:\s*([0-9]{2})rem\s*;", text)
    if width and 48 <= int(width[1]) <= 80:
        values["axis-desktop-width"] = width[1] + "rem"
    for language, step, hint in re.findall(
            r'--axis-hint-(ru|de|en)-([a-z_]+)\s*:\s*"([\w ,.?!«»()%+–—-]{1,180})"\s*;', text):
        if hint.strip() and any(step in steps for steps in DESKTOP_STEPS.values()):
            values[f"axis-hint-{language}-{step}"] = f'"{hint}"'
    return ":root{" + "".join(f"--{key}:{value};" for key, value in values.items()) + "}" if values else ""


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
