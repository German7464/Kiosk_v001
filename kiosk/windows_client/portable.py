import os
from pathlib import Path

from kiosk.updates.storage import HEX, load, require, safe_node, valid_id

from .site import private_folder


def profile_folder(program):
    preset = program / "first-run.json"
    fallback = program / "ScreenAxisData"
    if not os.path.lexists(preset):
        return fallback
    require(safe_node(preset).st_size <= 1024, "invalid_profile_path")
    settings = load(preset)
    require(isinstance(settings, dict), "invalid_profile_path")
    if "portable_id" not in settings:
        return fallback
    identifier = settings["portable_id"]
    require(valid_id(identifier, HEX) and settings.get("role") == "portable"
            and settings.get("language") in ("ru", "de", "en")
            and not os.path.lexists(fallback / "screen.json"), "invalid_profile_path")
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    require(local.is_absolute() and local.resolve() == local and local.is_dir()
            and not (local / "ScreenAxis" / "Portable" / identifier).is_relative_to(program),
            "invalid_profile_path")
    for name in ("ScreenAxis", "Portable", identifier):
        local = private_folder(local / name)
    return local / "ScreenAxisData"
