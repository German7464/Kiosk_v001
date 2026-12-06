import os
from pathlib import Path
from tempfile import TemporaryFile

from kiosk.updates.platform import check_read_access
from kiosk.updates.storage import ENTRY, RUNTIME_FOLDERS, UpdateError, files, require, safe_node


PLACEHOLDER = "0" * 32


def windows_length(path):
    return len(str(path).encode("utf-16-le", errors="surrogatepass")) // 2


def legacy_paths():
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] != 1
    except OSError:
        return True


def path_error(error):
    code = getattr(error, "winerror", None)
    if code == 206:
        return "windows_path_limit"
    if code in (32, 33):
        return "update_file_busy"
    if code in (2, 3) and error.filename:
        name = os.path.abspath(error.filename)
        if windows_length(name) >= 248 and not name.startswith("\\\\?\\"):
            extended = "\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name
            try:
                if Path(extended).is_dir():
                    with os.scandir(extended):
                        pass
                else:
                    Path(extended).stat()
            except OSError:
                pass
            else:
                return "windows_path_limit"
    return None


def check_target(root, relative, legacy, database=False):
    path = root / relative
    if os.name == "nt" and database:
        require(windows_length(path.with_name(path.name + "-journal")) < 260, "windows_path_limit")
    if legacy:
        require(windows_length(path) < 260
                and all(windows_length(parent) < 248 for parent in path.parents), "windows_path_limit")


def project_paths(installation, active, payload, external=None, *, use_candidate_program=False):
    from kiosk.updates.data import DATABASES, program_files

    legacy = legacy_paths()
    data = installation.data(active["slot"])
    program = installation.program(active["slot"])
    candidate = installation.slot(PLACEHOLDER)
    recovery = installation.state / "recovery" / PLACEHOLDER
    try:
        for root, relative in ((installation.root, ENTRY), (candidate, "migration.json"),
                               (installation.state, ".update-report.json." + PLACEHOLDER),
                               (installation.state / "requests", "." + PLACEHOLDER + ".drain." + PLACEHOLDER)):
            check_target(root, relative, legacy)
        for name in payload:
            check_target(candidate / "program", name, legacy)
        data_paths = []
        for folder in (data / name for name in RUNTIME_FOLDERS):
            try:
                safe_node(folder)
            except FileNotFoundError as error:
                if path_error(error):
                    raise
                continue
            for path in files(folder):
                name = path.relative_to(data).as_posix()
                if any(name.startswith(database + "-") for database in DATABASES):
                    continue
                data_paths.append((name, path))
        program_paths = list(payload) if use_candidate_program else [
            path.relative_to(program).as_posix() for path in program_files(program)
        ]
        for name, path in data_paths:
            check_target(candidate / "data", name, legacy, name in DATABASES)
            check_target(recovery / "data", name, legacy, name in DATABASES)
            if not name.startswith("instance/browser/"):
                check_read_access(path)
        for name in program_paths:
            check_target(recovery / "program", name, legacy)
        with TemporaryFile(dir=installation.state):
            pass
    except OSError as error:
        code = path_error(error)
        if code:
            raise UpdateError(code) from error
        raise
    if external is not None:
        try:
            parent = external.resolve(strict=True)
            destination = parent / ("Kiosk-recovery-" + PLACEHOLDER)
            require(not parent.is_relative_to(installation.root) and not installation.root.is_relative_to(destination),
                    "external_copy_inside_installation")
            for name, _ in data_paths:
                check_target(destination / "data", name, legacy, name in DATABASES)
            for name in program_paths:
                check_target(destination / "program", name, legacy)
            check_target(destination / "entry", "update-trust.json", legacy)
            with TemporaryFile(dir=parent):
                pass
        except (OSError, UpdateError) as error:
            code = str(error) if isinstance(error, UpdateError) else path_error(error)
            raise UpdateError("external_path_limit" if code == "windows_path_limit" else
                              "external_path_unavailable") from error
