import uuid

from kiosk.updates.data import compare_data, copy_data, copy_file, program_files, snapshot_program
from kiosk.updates.package import ensure_space, trust_keys, validate_manifest
from kiosk.updates.platform import private_directory
from kiosk.updates.signature import verify
from kiosk.updates.storage import CLI, ENTRY, decode, digest, files, load, require, write


PROOF = ("release-manifest.json", "release-manifest.sig")


def entries(root):
    return {path.relative_to(root).as_posix(): digest(path) for path in files(root)
            if path != root / "receipt.json"}


def recovery_point(installation, active, identifier, cancelled):
    point = installation.state / "recovery" / identifier
    point.mkdir()
    slot = active["slot"]
    copy_data(installation.data(slot), point / "data", cancelled)
    compare_data(installation.data(slot), point / "data")
    snapshot_program(installation.program(slot), point / "program", cancelled)
    for name in PROOF:
        path = installation.slot(slot) / name
        if path.exists():
            copy_file(path, point / name, cancelled)
    entry = point / "entry"
    entry.mkdir()
    for name in (ENTRY, CLI, "update-trust.json"):
        copy_file(installation.root / name, entry / name, cancelled)
    write(point / "receipt.json", {"release": active, "files": entries(point)})
    verify_point(point, installation)
    return point


def verify_point(point, installation):
    record = load(point / "receipt.json")
    require(isinstance(record, dict) and set(record) == {"release", "files"} and entries(point) == record["files"],
            "invalid_recovery_copy")
    verify_program(point, installation, record["release"])
    return record["release"]


def verify_program(point, installation, release):
    identity = {key: release[key] for key in ("version", "build", "schema")}
    program = point / "program"
    require(load(program / "_internal/update-release.json") == identity, "backup_release_mismatch")
    if (point / PROOF[0]).exists():
        raw = (point / PROOF[0]).read_bytes()
        manifest = decode(raw)
        key = trust_keys(installation).get(manifest["key"])
        require(key is not None, "untrusted_signing_key")
        verify(key, raw, (point / PROOF[1]).read_bytes())
        validate_manifest(manifest)
        require(identity == {key: manifest[key] for key in identity}, "backup_release_mismatch")
        indexed = {path.relative_to(program).as_posix(): {"sha256": digest(path), "size": path.stat().st_size}
                   for path in files(program)}
        require(indexed == manifest["files"], "backup_payload_mismatch")
    else:
        seed = installation.root / "seed"
        require(load(seed / "_internal/update-release.json") == identity, "matching_seed_required")
        trusted = {path.relative_to(seed).as_posix(): digest(path) for path in program_files(seed)}
        actual = {path.relative_to(program).as_posix(): digest(path) for path in files(program)}
        require(trusted == actual, "backup_payload_mismatch")


def external_copy(point, parent, installation, cancelled):
    parent = parent.resolve(strict=True)
    require(not parent.is_relative_to(installation.root) and not installation.root.is_relative_to(parent / point.name),
            "external_copy_inside_installation")
    ensure_space(parent, sum(path.stat().st_size for path in files(point)) + 8 * 1024**2)
    destination = parent / f"Kiosk-recovery-{uuid.uuid4().hex}"
    private_directory(destination)
    for path in files(point):
        relative = path.relative_to(point)
        if relative.as_posix() != "receipt.json":
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            copy_file(path, target, cancelled)
    require(entries(destination) == load(point / "receipt.json")["files"], "copy_verification_failed")
    copy_file(point / "receipt.json", destination / "receipt.json", cancelled)
    verify_point(destination, installation)
    return destination


def restore_copy(installation, point):
    from kiosk.updates.data import inspect_media
    from kiosk.updates.migrations import validate_schema

    known = verify_point(point, installation)
    ensure_space(installation.state, sum(path.stat().st_size for path in files(point)) + 64 * 1024**2)
    identifier = uuid.uuid4().hex
    target = installation.slot(identifier)
    target.mkdir()
    snapshot_program(point / "program", target / "program", lambda: None)
    for name in PROOF:
        if (point / name).exists():
            copy_file(point / name, target / name)
    verify_program(target, installation, known)
    copy_data(point / "data", target / "data")
    compare_data(point / "data", target / "data")
    inspect_media(target / "data")
    validate_schema(target / "data", known["schema"])
    return {**known, "slot": identifier}
