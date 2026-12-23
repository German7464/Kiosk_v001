import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.updates.platform import private_directory
from kiosk.updates.storage import digest, require, safe_node, write


ROLES = ("combined", "server", "display", "portable")
REQUIRED = {
    "ScreenAxis.exe", "_internal/display-lab/baseline.kiosk-update", "_internal/display-lab/update-trust.json",
    "_internal/display-lab/lab.json",
}


def portable_preset(language):
    return {"role": "portable", "language": language, "portable_id": uuid4().hex}


def package(runtime, assets):
    assets.mkdir()
    target = assets / "runtime.zip"
    with ZipFile(target, "x", ZIP_DEFLATED) as archive:
        for path in sorted(runtime.rglob("*")):
            safe_node(path)
            name = path.relative_to(runtime).as_posix()
            require(name == "ScreenAxis.exe" or name.split("/")[0] == "_internal", "unexpected_runtime_data")
            if path.is_file():
                archive.write(path, name)
        require(REQUIRED.issubset(archive.namelist()), "missing_runtime")
    (assets / "runtime.sha256").write_text(digest(target), encoding="ascii")


def checked_path(root, entry):
    name = entry.filename
    pieces = name.split("/")
    require(name == entry.orig_filename and (name == "ScreenAxis.exe" or pieces[0] == "_internal")
            and all(piece not in ("", ".", "..") and piece.rstrip(" .") == piece
                    and not any(c in piece for c in "/\\:") and not os.path.isreserved(piece) for piece in pieces)
            and not stat.S_ISLNK(entry.external_attr >> 16), "invalid_runtime_path")
    return root.joinpath(*pieces)


def install(assets, destination, role, language, *, progress=lambda *_: None):
    require(role in ROLES and language in ("ru", "de", "en"), "unknown_role")
    destination = Path(destination).absolute()
    parent = destination.parent
    require(parent.is_dir() and destination.resolve() == destination and not os.path.lexists(destination),
            "fresh_folder_required")
    expected = (assets / "runtime.sha256").read_text(encoding="ascii")
    with (assets / "runtime.zip").open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == expected, "damaged_runtime")
        source.seek(0)
        with ZipFile(source) as archive, tempfile.TemporaryDirectory(dir=parent) as work:
            require(REQUIRED.issubset(archive.namelist()), "missing_runtime")
            total = sum(entry.file_size for entry in archive.infolist())
            require(shutil.disk_usage(parent).free >= total + 64 * 1024**2, "insufficient_disk_space")
            completed = 0
            root = Path(work) / "program"
            private_directory(root)
            for entry in archive.infolist():
                path = checked_path(root, entry)
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as stream, path.open("xb") as target:
                    while chunk := stream.read(1024**2):
                        target.write(chunk)
                        completed += len(chunk)
                        progress(completed, total)
            require(completed == total and not os.path.lexists(destination), "fresh_folder_required")
            preset = portable_preset(language) if role == "portable" else {"role": role, "language": language}
            write(root / "first-run.json", preset)
            root.rename(destination)
    return destination / "ScreenAxis.exe"
