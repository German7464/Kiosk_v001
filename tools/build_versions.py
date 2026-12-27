from android import build as android
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import BUNDLE_FORMAT, COMPONENTS, dependency_order
from kiosk.updates.storage import require, version_order
from kiosk.windows_client.site import LAB_VERSION


ADOPTED = {"server": "1.0.0-light.16", "pages": "1.0.0-light.15", "windows": "1.0.0-light.16", "android": "1.0.0-light.17"}
START = {"server": LAB_VERSION, "pages": BUNDLED_WEB_VERSION, "windows": LAB_VERSION, "android": "1.0.0-light.17"}
NEXT = {"server": "1.0.0-light.23", "pages": "1.0.0-light.23", "windows": "1.0.0-light.23", "android": "1.0.0-light.18"}


def describe(mode, versions):
    require(set(versions) == set(COMPONENTS), "missing_component")
    for value in versions.values():
        major, minor, patch, build = version_order(value)
        require((major, minor, patch) == (1, 0, 0) and build > 0 and value == f"1.0.0-light.{build}",
                "invalid_release_version")
    code = version_order(versions["android"])[-1]
    return {"product": versions["server"], "components": versions, "schema": 2, "format": BUNDLE_FORMAT,
            "android_version_code": code, "android_version_name": android.version_name(mode, code)}


def update_plan(selected, targets=None, *, source=START):
    require(selected and len(set(selected)) == len(selected) and set(selected) <= set(COMPONENTS),
            "invalid_bundle_parts")
    targets = NEXT if targets is None else targets
    versions = {**source, **{name: targets[name] for name in selected}}
    plan = {}
    for name in COMPONENTS:
        if name in selected:
            needs = {} if name == "server" else {"server": versions["server"]}
            if name in ("windows", "android"):
                needs["pages"] = versions["pages"]
            plan[name] = {"version": versions[name], "requires": needs}
    return versions, plan, dependency_order(plan, source)
