from kiosk.features.api.pages import STYLE
from kiosk.updates.desktop_contract import desktop_contract
from kiosk.updates.page_install import refresh_pages
from kiosk.updates.storage import UpdateError


def appearance_css(style):
    if not isinstance(style, bytes):
        return ""
    try:
        contract = desktop_contract(style)
    except UpdateError:
        return ""
    values = dict(contract.get("style", {}))
    for language, hints in contract.get("hints", {}).items():
        for step, hint in hints.items():
            values[f"axis-hint-{language}-{step}"] = f'"{hint}"'
    return ":root{" + "".join(f"--{key}:{value};" for key, value in values.items()) + "}" if values else ""


def selected_style(desktop):
    try:
        if desktop.site:
            pages = desktop.site.app.extensions["display_pages"]
            refresh_pages(desktop.site.installation, pages)
            version = pages.active
            return version, pages.controls[version]
        display = desktop.display
        snapshot = display and display.snapshot
        if snapshot:
            return snapshot.version["web_version"], snapshot.page(STYLE)
    except (OSError, ValueError, UpdateError, KeyError):
        pass
    return "", b""


def presentation_css(desktop):
    return appearance_css(selected_style(desktop)[1])


def presentation(desktop, language):
    version, style = selected_style(desktop)
    try:
        result = desktop_contract(style).copy()
    except UpdateError:
        return version, {}
    for key in ("labels", "hints"):
        if key in result:
            result[key] = result[key].get(language, {})
    return version, result
