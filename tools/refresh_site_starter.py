import argparse
import hashlib
import os
import sqlite3
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.device_transport import TransportError
from kiosk.device_transport.identity import Identity
from kiosk.display_cache import signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import Delivery
from kiosk.updates.data import database_path, read_database
from kiosk.updates.device_schema import validate_devices
from kiosk.updates.operations import administrator
from kiosk.updates.package import MAX_MANIFEST, PLATFORM, SUFFIX, ensure_space, open_package, validate_keys
from kiosk.updates.page_install import checked_controls, compatible_pages, page_state, read_payload
from kiosk.updates.platform import Busy, file_lock, private_directory
from kiosk.updates.storage import (
    Installation, UpdateError, canonical, decode, digest, files, load, require, safe_node, sync_file, write,
)
from kiosk.windows_client.runtime_package import RELEASE, TRUST, checked_archive, signed_part, transfer, version
from tools.site_recovery import owner


VERSION = "1.0.0-light.16"
EXE = "ScreenAxis.exe"
MARKER = "_internal/display-lab/starter.json"
JOURNAL = ".starter-transition"


def original(exe, runtime):
    require(not (runtime / MARKER).exists(), "already_updated")
    release = load(runtime / RELEASE)
    require(version(release) == release["version"] == VERSION, "unsupported_source_release")
    checksums = {}
    for path in (exe, *files(runtime / "_internal")):
        require(safe_node(path).st_nlink == 1, "invalid_program_file")
        checksums[EXE if path == exe else path.relative_to(runtime).as_posix()] = digest(path)
    return {"platform": PLATFORM, "schema": 2, "coordinator": 1, "build": release["build"],
            "source": hashlib.sha256(canonical(checksums)).hexdigest()}


def pack_starter(previous, runtime, output):
    require(load(previous / TRUST) == load(runtime / TRUST), "untrusted_signing_key")
    marker = original(previous / EXE, previous)
    release = load(runtime / RELEASE)
    require(version(release) == release["version"] == VERSION and release["build"] != marker["build"],
            "wrong_release")
    with ZipFile(output, "x", ZIP_DEFLATED) as archive:
        for path in (runtime / EXE, *files(runtime / "_internal")):
            name = path.relative_to(runtime).as_posix()
            require(name != MARKER, "unexpected_runtime_data")
            archive.write(path, name)
        archive.writestr(MARKER, canonical(marker))


def prepare(previous, runtime, output):
    from PyInstaller.archive.readers import CArchiveReader
    from tools.clean_inventory import check_runtime

    check_runtime(runtime, load(runtime / TRUST), load(runtime / RELEASE))
    predecessor = CArchiveReader(str(previous / EXE)).open_embedded_archive("PYZ.pyz")
    require("kiosk.windows_client.site" in predecessor.toc and "kiosk.windows_client.site_update" not in predecessor.toc,
            "unsupported_source_release")
    archive = CArchiveReader(str(runtime / EXE))
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    require({"kiosk.windows_client.site_update", "kiosk.windows_client.site_trial"} <= modules.keys(),
            "missing_coordinator")
    pack_starter(previous, runtime, output)


def stage(job, package, keys):
    private_directory(job)
    with open_package(package, keys, reader=Delivery) as delivery:
        require(set(delivery.members) == {"windows"}, "starter_only_required")
        ensure_space(job, delivery.bytes + 64 * 1024**2)
        delivery.transfer(job / "parts")
        for name, value in (("manifest.json", delivery.raw), ("manifest.sig", delivery.signature)):
            path = job / name
            path.write_bytes(value)
            sync_file(path)
        (job / "previous").mkdir()
        (job / "next").mkdir()
        transfer(job / "parts/windows", job / "next", delivery.members["windows"], keys)


def check_site(root, site, credentials):
    require(load(root / "ScreenAxisData/screen.json")["role"] in ("server", "combined"), "server_required")
    require(not site.intent.exists() and not (site.root.parent / "runtime/server.json").exists(), "recovery_required")
    plan = site.state / "software/plan.json"
    require(not plan.exists() or load(plan)["closed"] is True, "rollout_active")
    active = site.active()
    require(active["version"] == VERSION and active["schema"] == 2, "unsupported_source_release")
    data = site.data(active["slot"])
    require(data.resolve() == data and database_path(data).resolve() == database_path(data), "invalid_profile_path")
    validate_devices(data)
    administrator(data, **credentials)
    identity = Identity(site.state / "identity", "server", False)
    with read_database(database_path(data)) as database:
        require(database.execute("SELECT public_key FROM site_identity").fetchone() == (identity.public_key,),
                "site_identity_mismatch")
    return active


def check_pages(site, active, runtime, keys):
    assets = runtime / Path(RELEASE).parent
    verify = signed_pages(keys, {"server": VERSION})
    version_id = BUNDLED_WEB_VERSION
    baseline = verify(read_payload(assets / "baseline.kiosk-update"), version_id)
    checked_controls(BytesIO(baseline), version_id)
    selected = page_state(site)
    for label in ("previous", "current"):
        if identity := selected[label]:
            payload = read_payload(site.state / "pages" / (identity + SUFFIX))
            require(hashlib.sha256(payload).hexdigest() == identity, "payload_hash_mismatch")
            with open_package(BytesIO(payload), keys, reader=Delivery) as delivery:
                require(set(delivery.members) == {"pages"}, "invalid_bundle_parts")
                verified = delivery.members["pages"]["version"]
            checked_controls(BytesIO(verify(payload, verified)), verified, baseline=baseline)
            if label == "current":
                version_id = verified
    with read_database(database_path(site.data(active["slot"]))) as database:
        compatible_pages(database, version_id)


def select(site, release):
    site.commit(release)
    write(site.root / "display-site.json", release)


def restore(root, site, job, original_release):
    previous = job / "previous"
    if not (previous / EXE).exists():
        return
    require(not (root / EXE).exists(), "unexpected_program_file")
    if (previous / "_internal").exists():
        if (root / "_internal").exists():
            (root / "_internal").rename(job / "next/_internal")
        (previous / "_internal").rename(root / "_internal")
    if site.active() != original_release:
        site.commit(original_release)
    stamp = site.root / "display-site.json"
    if load(stamp) != original_release:
        write(stamp, original_release)
    (previous / EXE).rename(root / EXE)


def switch(root, site, job, active, keys):
    previous, candidate = job / "previous", job / "next"
    for path in (job, previous, candidate, job / "parts", job / "parts/windows"):
        safe_node(path)
    require((candidate / EXE).is_file(), "already_updated")
    raw, signature = job / "manifest.json", job / "manifest.sig"
    require(safe_node(raw).st_size <= MAX_MANIFEST and safe_node(signature).st_size <= 512, "invalid_manifest")
    manifest = raw.read_bytes()
    part = signed_part(manifest, signature.read_bytes(), keys)
    require(set(decode(manifest)["parts"]) == {"windows"} and part["version"] == VERSION
            and part["requires"] == {"server": VERSION}, "wrong_release")
    outgoing = previous if (previous / "_internal").exists() else root
    exe = previous / EXE if (previous / EXE).exists() else root / EXE
    marker = original(exe, outgoing)
    archive = job / "parts/windows"
    with checked_archive(archive, candidate, part, keys) as (source, _, _):
        require(MARKER in source.namelist() and source.getinfo(MARKER).file_size <= 1024
                and source.read(MARKER) == canonical(marker), "unsupported_source_release")
        updated = decode(source.read(RELEASE))
    prior = {**active, "build": marker["build"]}
    require(updated["version"] == VERSION and updated["build"] != marker["build"], "wrong_release")
    target = {**prior, "build": updated["build"]}
    allowed = (prior, target) if exe.parent == previous else (prior,)
    require(active in allowed and load(site.root / "display-site.json") in allowed, "selection_changed")
    if outgoing == previous and (root / "_internal").exists():
        safe_node(root / "_internal")
        require(not (candidate / "_internal").exists() and load(root / MARKER) == marker, "unexpected_program_file")
    restore(root, site, job, prior)
    transfer(archive, candidate, part, keys, verify_only=True)
    check_pages(site, prior, candidate, keys)
    if job.parent != root:
        job.rename(root / JOURNAL)
        job = root / JOURNAL
    try:
        (root / EXE).rename(job / "previous" / EXE)
        (root / "_internal").rename(job / "previous/_internal")
        (job / "next/_internal").rename(root / "_internal")
        select(site, target)
        (job / "next" / EXE).rename(root / EXE)
    except Exception:
        restore(root, site, job, prior)
        raise


def refresh(root, package=None, **credentials):
    root = Path(root).absolute()
    require(os.name == "nt" and root.resolve() == root, "local_installation_required")
    from kiosk.updates.platform import drive_type

    require(drive_type(root.anchor) == 3, "local_installation_required")
    home = root / "ScreenAxisData"
    site = Installation(home / "site")
    supervisor = home / "runtime/supervisor.lock"
    service = site.state / "identity/service.lock"
    for path in (home, home / "runtime", home / "site", site.state, site.state / "identity", supervisor, service,
                 site.active_path, site.root / "display-site.json", home / "screen.json"):
        safe_node(path)
    if os.path.lexists(site.gate):
        safe_node(site.gate)
    with file_lock(supervisor), file_lock(service), file_lock(site.gate):
        active = check_site(root, site, credentials)
        job = root / JOURNAL
        if package is None:
            safe_node(job)
            old = job / "previous"
            keys = validate_keys(load((old if (old / "_internal").exists() else root) / TRUST))
            switch(root, site, job, active, keys)
        else:
            require(not os.path.lexists(job), "existing_transition")
            keys = validate_keys(load(root / TRUST))
            with tempfile.TemporaryDirectory(dir=root) as work:
                prepared = Path(work) / "pending"
                stage(prepared, package, keys)
                switch(root, site, prepared, active, keys)


def main():
    parser = argparse.ArgumentParser(description="One-time .16 site starter transition on Windows.")
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("prepare")
    for name in ("previous", "runtime", "output"):
        build.add_argument(name, type=Path)
    apply = commands.add_parser("apply")
    apply.add_argument("root", type=Path)
    apply.add_argument("package", type=Path)
    commands.add_parser("resume").add_argument("root", type=Path)
    options = parser.parse_args()
    try:
        if options.action == "prepare":
            prepare(options.previous, options.runtime, options.output)
            print("Prepared the Windows part. Sign it with the original release authority.")
        else:
            refresh(options.root, getattr(options, "package", None), **owner())
            print("Starter updated. Open ScreenAxis.exe in the original installation.")
    except Busy:
        print("Close SCREEN AXIS and the server before continuing.", file=sys.stderr)
        return 1
    except (UpdateError, TransportError) as error:
        print("Stopped.", str(error), file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt, OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        print("Check the installation and the package. Resume an interrupted transition with resume.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
