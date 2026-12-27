import sys
from pathlib import Path

from kiosk.updates.storage import HEX, UpdateError, digest, require, safe_node, valid_id, version_order

from . import setup_windows as setup
from .retained_server import matches, record, release
from .runtime_package import version


def confirmed_version(desktop, runtime):
    root = desktop.program
    require(runtime.root == root and runtime.home == desktop.folder / "runtime", "invalid_installation")
    state = runtime.state()
    slot = state["active"]
    require(slot is None or valid_id(slot, HEX), "invalid_selection")
    pending = state["pending"]
    server = desktop.options["role"] in ("server", "combined")
    require(pending is None or server and pending["phase"] == "delivery" and pending["slot"] == slot, "wrong_trial")
    program = runtime.home / slot / "program" if slot else root
    executable = program / setup.PROGRAM
    require(executable == Path(sys.executable) and executable.resolve() == executable
            and safe_node(executable).st_nlink == 1 and desktop.resources / "lab.json" == program / setup.RELEASE,
            "wrong_release")
    identity = record(program / setup.RELEASE)
    windows = version(identity)
    if server:
        site = desktop.folder / "site"
        selected = release(record(site / "store/active.json"))
        require(selected == record(site / "display-site.json") and matches(identity, selected), "wrong_release")
    else:
        require(state["version"] == windows, "wrong_release")
    return windows


def update_registration(root, production, uninstaller, owner, windows):
    import winreg

    path = setup.UNINSTALL + "\\" + setup.product_id(production) + "_is1"
    access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, access=access) as key:
        def read(name):
            value, kind = winreg.QueryValueEx(key, name)
            require(kind == winreg.REG_SZ and isinstance(value, str), "invalid_installation")
            return value

        require(read("DisplayName") == setup.product_name(production) and Path(read("InstallLocation")) == root
                and read("UninstallString") in (str(uninstaller), f'"{uninstaller}"'), "invalid_installation")
        previous = read("DisplayVersion")
        version_order(previous)
        if previous == windows:
            return
        for path, field in ((root / setup.TRUST, "trust"), (root / setup.PROGRAM, "program")):
            require(path.resolve() == path and safe_node(path).st_nlink == 1 and digest(path) == owner[field],
                    "invalid_installation")
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, windows)


def sync_installed_version(desktop, runtime):
    if not getattr(sys, "frozen", False):
        return
    try:
        root = desktop.program
        if (desktop.folder != root / setup.DATA or not isinstance(desktop.options, dict)
                or desktop.options.get("role") not in setup.ROLES[:3]
                or not (root / setup.OWNER).is_file()):
            return
        setup.checked_root(root)
        preset = setup.read_record(root / setup.PRESET)
        if preset.get("role") not in setup.ROLES[:3] or "portable_id" in preset or setup.maintenance_active(root):
            return
        windows = confirmed_version(desktop, runtime)
        production = setup.read_record(root / setup.OWNER)["product"] == setup.product_id(True)
        owner = setup.check_record(root, production)
        require(setup.previous(production) == root and preset == {key: owner[key] for key in ("role", "language")},
                "invalid_installation")
        update_registration(root, production, setup.uninstaller(root, production), owner, windows)
    except (ImportError, OSError, ValueError, TypeError, KeyError, RuntimeError, UpdateError):
        return
