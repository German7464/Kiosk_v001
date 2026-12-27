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
ROOT_BLOCK = re.compile(r"(?:\A|(?<=}))\s*:root\s*\{([^{}]*)\}")
CSS_LITERAL = re.compile(r'''/\*.*?(?:\*/|\Z)|"(?:[^"\\]|\\.)*(?:"|\Z)|'(?:[^'\\]|\\.)*(?:'|\Z)''', re.S)
INVALID = "incompatible_display_pages"


@lru_cache(maxsize=8)
def stylesheet(style):
    require(isinstance(style, bytes) and len(style) <= 256 * 1024, INVALID)
    text = style.decode("utf-8", "replace")
    source = CSS_LITERAL.sub(lambda match: " " if match[0].startswith("/*") else match[0], text)
    syntax = CSS_LITERAL.sub(lambda match: " " * len(match[0]), source)
    return source, syntax


def controls_ready(style):
    syntax = stylesheet(style)[1]
    declarations = [field.strip() for block in ROOT_BLOCK.findall(syntax) for field in block.split(";")
                    if field.partition(":")[0].strip() == "--display-controls-ready"]
    return len(declarations) == 1 and declarations[0].partition(":")[2].strip() == "1"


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
    text, syntax = stylesheet(style)
    if "--axis-desktop-contract" not in syntax:
        return {}
    require(syntax.count("--axis-desktop-contract") == 1, INVALID)
    versions = CONTRACT.findall(syntax)
    if versions == ["1"]:
        return legacy(text)
    require(versions == ["2"] and "\ufffd" not in text, INVALID)
    blocks = [match for match in ROOT_BLOCK.finditer(syntax) if "--axis-desktop-contract" in match[1]]
    require(len(blocks) == 1 and len(blocks[0][1]) <= 16384, INVALID)
    block = text[blocks[0].start(1):blocks[0].end(1)]
    require(len(RESERVED.findall(syntax)) == len(RESERVED.findall(blocks[0][1])), INVALID)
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
