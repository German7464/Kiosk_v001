import re
from functools import lru_cache

from kiosk.core.diagnostic_training import DESKTOP_STEPS
from kiosk.updates.storage import UpdateError, require


COLORS = ("button", "button-end", "on-button", "accent", "link", "focus", "background", "background-end")
ORDERS = {
    "quick": ("manage", "open", "pending", "register"),
    "tabs": ("settings", "diagnostics", "service"),
    "support": DESKTOP_STEPS["support"],
}
STEPS = frozenset(step for group in DESKTOP_STEPS.values() for step in group)
RESERVED = re.compile(r"--axis-(?:desktop|hint|text)-")
CONTRACT = re.compile(r"--axis-desktop-contract\s*:\s*([^;\s]+)\s*;")
INVALID = "incompatible_display_pages"


def setting(result, name, value):
    label = re.fullmatch(r"(hint|text)-(ru|en|de)-([a-z_]+)", name)
    if label:
        kind, language, key = label.groups()
        hint = kind == "hint"
        require(key in (STEPS if hint else ("guide", "discover")), INVALID)
        match = re.fullmatch(r'"([\w ,.?!«»„“”()%+–—-]{1,180})"', value)
        require(match and match[1].strip() and (hint or len(match[1]) <= 60), INVALID)
        result.setdefault("hints" if hint else "labels", {}).setdefault(language, {})[key] = match[1]
        return
    require(name.startswith("desktop-"), INVALID)
    key = name.removeprefix("desktop-")
    if key in ORDERS:
        order = value.split()
        require(len(order) == len(ORDERS[key]) and set(order) == set(ORDERS[key]), INVALID)
        result[key] = order
    elif key == "guide":
        require(value in ("catalogue", "resume"), INVALID)
        result[key] = value
    elif key == "repeat":
        require(value in ORDERS["support"], INVALID)
        result[key] = value
    else:
        if key in COLORS:
            require(re.fullmatch(r"#[0-9a-fA-F]{6}", value), INVALID)
            prop = "theme-" + key
        elif key == "radius":
            require(re.fullmatch(r"[0-9]{1,2}px", value) and 2 <= int(value[:-2]) <= 24, INVALID)
            prop = "axis-desktop-radius"
        elif key == "width":
            require(re.fullmatch(r"[0-9]{2}rem", value) and 48 <= int(value[:-3]) <= 80, INVALID)
            prop = "axis-desktop-width"
        else:
            raise UpdateError(INVALID)
        result.setdefault("style", {})[prop] = value


def legacy(text):
    result = {}
    for name, value in re.findall(r"--axis-(desktop-[a-z-]+|hint-[a-z_]+-[a-z_]+)\s*:\s*([^;{}]+);", text):
        if name.startswith("hint-") or name.removeprefix("desktop-") in (*COLORS, "width", "radius"):
            try:
                setting(result, name, value.strip())
            except UpdateError:
                pass
    return result


@lru_cache(maxsize=8)
def desktop_contract(style):
    require(isinstance(style, bytes) and len(style) <= 256 * 1024, INVALID)
    if b"--axis-desktop-contract" not in style:
        return {}
    text = style.decode("utf-8", "replace")
    require(text.count("--axis-desktop-contract") == 1, INVALID)
    versions = CONTRACT.findall(text)
    if versions == ["1"]:
        return legacy(text)
    require(versions == ["2"] and "\ufffd" not in text, INVALID)
    blocks = [block for block in re.findall(r":root\s*\{([^{}]*)\}", text) if "--axis-desktop-contract" in block]
    require(len(blocks) == 1 and len(blocks[0]) <= 16384, INVALID)
    block = blocks[0]
    require(len(RESERVED.findall(text)) == len(RESERVED.findall(block)), INVALID)
    result, seen = {}, set()
    for field in block.split(";"):
        if not field.strip():
            continue
        name, separator, value = field.partition(":")
        name, value = name.strip(), value.strip()
        require(separator and name not in seen, INVALID)
        seen.add(name)
        if name == "--display-controls-ready":
            require(value == "1", INVALID)
        elif name == "--axis-desktop-contract":
            require(value == "2", INVALID)
        else:
            require(name.startswith("--axis-"), INVALID)
            setting(result, name.removeprefix("--axis-"), value)
    require("--axis-desktop-contract" in seen, INVALID)
    return result
