import json
import re
import sqlite3
import unicodedata
from contextlib import closing


ACTIVE_KEY = "active_appearance"
DEFAULT_THEME = "screen_axis"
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
SCREEN_AXIS = {
    "background": "#0a142d", "background_end": "#222355", "background_mode": "gradient",
    "accent": "#64e7fa", "button": "#70e9fa", "button_end": "#a4baff", "on_button": "#101835",
    "text": "#f2f6ff", "muted": "#becbeb", "panel": "#152348", "border": "#788ebc",
    "link": "#8fe6ff", "focus": "#f7cd81", "font": "system",
}
BUILTINS = {
    "classic": CLASSIC,
    DEFAULT_THEME: SCREEN_AXIS,
    "dark": DARK,
    "orange": {
        "background": "#fff9ef", "background_end": "#ffe5ca", "background_mode": "gradient",
        "accent": "#8f3208", "button": "#df6704", "button_end": "#e05c0a", "on_button": "#231208",
        "text": "#302019", "muted": "#674e3d", "panel": "#fffbf5", "border": "#92654d",
        "link": "#8a3209", "focus": "#9e3a06", "font": "verdana",
    },
    "ocean": {
        "background": "#f0faff", "background_end": "#d3ebf3", "background_mode": "gradient",
        "accent": "#155470", "button": "#135d77", "button_end": "#17675f", "on_button": "#ffffff",
        "text": "#122d3c", "muted": "#3e5b68", "panel": "#fafdff", "border": "#517583",
        "link": "#145271", "focus": "#185d79", "font": "arial",
    },
    "forest": {
        "background": "#101f1b", "background_end": "#1d362c", "background_mode": "gradient",
        "accent": "#ace0b7", "button": "#a7e1ab", "button_end": "#80cda9", "on_button": "#102419",
        "text": "#edf7ef", "muted": "#bed2c6", "panel": "#193027", "border": "#829e8c",
        "link": "#a4e1c4", "focus": "#f0d48a", "font": "system",
    },
    "plum": {
        "background": "#20142c", "background_end": "#39233d", "background_mode": "gradient",
        "accent": "#eab7ea", "button": "#e3b8f1", "button_end": "#d99bc5", "on_button": "#281535",
        "text": "#fff1fb", "muted": "#d6bed5", "panel": "#2d2037", "border": "#a688a8",
        "link": "#edc2e9", "focus": "#f5cda9", "font": "georgia",
    },
    "graphite": {
        "background": "#171a1f", "background_end": "#282d35", "background_mode": "gradient",
        "accent": "#e5e9ef", "button": "#ebedf1", "button_end": "#bdc6d2", "on_button": "#20242a",
        "text": "#f1f3f5", "muted": "#c2c8cf", "panel": "#22262d", "border": "#909aa5",
        "link": "#b9d8f6", "focus": "#f2cd88", "font": "arial",
    },
    "sand": {
        "background": "#fcf8ec", "background_end": "#eadebf", "background_mode": "gradient",
        "accent": "#455238", "button": "#425438", "button_end": "#595235", "on_button": "#fffdf1",
        "text": "#322b22", "muted": "#5d5143", "panel": "#fffcf3", "border": "#756b54",
        "link": "#4c5436", "focus": "#5b5231", "font": "georgia",
    },
}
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


def read_saved_appearance(database):
    row = database.execute("SELECT value FROM settings WHERE key=?", (ACTIVE_KEY,)).fetchone()
    if row:
        try:
            data = json.loads(row[0])
            if isinstance(data, dict) and isinstance(data.get("id"), str):
                theme_id = data["id"]
                if theme_id in BUILTINS or database.execute(
                    "SELECT 1 FROM appearance_themes WHERE id=?", (theme_id,)
                ).fetchone():
                    return {"id": theme_id, "palette": normalize_palette(data.get("palette"))}
        except ValueError:
            pass


def read_active(database):
    return read_saved_appearance(database) or {"id": DEFAULT_THEME, "palette": SCREEN_AXIS}


def public_appearance(database, palette=None):
    palette = palette or read_active(database)["palette"]
    return {"palette": palette, "standard_decor": standard_decor(palette), "dark": luminance(palette["panel"]) < 0.179}


def css_variables(palette):
    return ";".join(f"--theme-{key.replace('_', '-')}:{palette[key]}" for key in COLORS)


def load_local_palette(path):
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.15)) as database:
            return read_active(database)["palette"]
    except (OSError, sqlite3.Error):
        return SCREEN_AXIS
