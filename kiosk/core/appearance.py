import json
import re
import sqlite3
import unicodedata
from contextlib import closing


ACTIVE_KEY = "active_appearance"
CLASSIC = {
    "background": "#fbfcff", "background_end": "#edf2ff", "background_mode": "decorative",
    "accent": "#4f46e5", "button": "#6d5dfc", "button_end": "#2563eb", "on_button": "#ffffff",
    "text": "#172033", "muted": "#46566f", "panel": "#ffffff", "border": "#65728a",
    "link": "#3730a3", "focus": "#493cd7", "font": "system",
}
DARK = {
    "background": "#0b111c", "background_end": "#17243b", "background_mode": "gradient",
    "accent": "#bcb5ff", "button": "#bcb5ff", "button_end": "#9cc9ff", "on_button": "#101728",
    "text": "#eff3fc", "muted": "#bcc8dd", "panel": "#1c2940", "border": "#8191b2",
    "link": "#a7ceff", "focus": "#f0ca82", "font": "system",
}
BUILTINS = {"classic": CLASSIC, "dark": DARK}
FONTS = {"arial": "Arial", "system": "Segoe UI", "verdana": "Verdana", "georgia": "Georgia"}
BACKGROUNDS = ("decorative", "gradient", "solid")
ENUMS = {"font": FONTS, "background_mode": BACKGROUNDS}
COLORS = tuple(key for key in CLASSIC if key not in ENUMS)
DECORATION = ("background", "background_end", "accent", "button", "button_end", "panel", "background_mode")
RESERVED_NAMES = {"classic", "dark", "klassisch", "dunkel", "классическая", "тёмная", "темная"}
HEX = re.compile(r"#[a-fA-F0-9]{6}")


def normalize_palette(palette):
    if not isinstance(palette, dict) or palette.keys() != CLASSIC.keys():
        raise ValueError("appearance.invalid")
    for key, value in palette.items():
        if not isinstance(value, str) or (value not in ENUMS[key] if key in ENUMS else not HEX.fullmatch(value)):
            raise ValueError("appearance.invalid")
    return {key: palette[key] if key in ENUMS else palette[key].lower() for key in CLASSIC}


def normalize_name(value):
    if not isinstance(value, str) or len(value) > 160:
        raise ValueError("appearance.invalid_name")
    name = " ".join(unicodedata.normalize("NFC", value).split())
    if not 1 <= len(name) <= 48 or any(unicodedata.category(char).startswith("C") for char in name):
        raise ValueError("appearance.invalid_name")
    key = name.casefold()
    if key in RESERVED_NAMES:
        raise ValueError("appearance.duplicate_name")
    return name, key


def rgb(color):
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def blend(first, second, amount):
    values = (round(a + (b - a) * amount) for a, b in zip(rgb(first), rgb(second)))
    return "#" + "".join(f"{value:02x}" for value in values)


def luminance(color):
    values = (channel / 255 for channel in rgb(color))
    linear = (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values)
    return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear))


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def standard_decor(palette):
    return all(palette[key] == CLASSIC[key] for key in DECORATION)


def contrast_issues(palette):
    background = palette["background"]
    end = background if palette["background_mode"] == "solid" else palette["background_end"]
    surfaces = [palette["panel"], *(blend(background, end, step / 10) for step in range(11))]
    if palette["background_mode"] == "decorative":
        surfaces.extend(blend(surface, palette["accent"], 0.12) for surface in surfaces[:])
    buttons = (blend(palette["button"], palette["button_end"], step / 20) for step in range(21))
    checks = (
        ("text", surfaces, 4.5), ("muted", surfaces, 4.5), ("link", surfaces, 4.5),
        ("accent", surfaces, 4.5), ("border", surfaces, 3), ("focus", surfaces, 3),
        ("on_button", buttons, 4.5),
    )
    return [key for key, colors, minimum in checks if any(contrast(palette[key], color) < minimum for color in colors)]


def read_active(database):
    row = database.execute("SELECT value FROM settings WHERE key=?", (ACTIVE_KEY,)).fetchone()
    if row:
        try:
            data = json.loads(row[0])
            if isinstance(data, dict) and isinstance(data.get("id"), str):
                return {"id": data["id"], "palette": normalize_palette(data.get("palette"))}
        except ValueError:
            pass
    return {"id": "classic", "palette": CLASSIC}


def public_appearance(database):
    palette = read_active(database)["palette"]
    return {"palette": palette, "standard_decor": standard_decor(palette), "dark": luminance(palette["panel"]) < 0.179}


def css_variables(palette):
    return ";".join(f"--theme-{key.replace('_', '-')}:{palette[key]}" for key in COLORS)


def load_local_palette(path):
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.15)) as database:
            return read_active(database)["palette"]
    except (OSError, sqlite3.Error):
        return CLASSIC
