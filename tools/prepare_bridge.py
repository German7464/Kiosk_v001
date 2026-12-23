import argparse
import hashlib
import platform
import subprocess
from datetime import datetime, timezone
from uuid import uuid4

from kiosk.updates.data import snapshot_program
from kiosk.updates.migrations import manifest_fixture
from kiosk.updates.package import FORMAT, compatible, ensure_space, open_package
from kiosk.updates.storage import HEX, UpdateError, canonical, digest, files, load, require, safe_node, valid_id
from tools.build_policy import RELEASE_TRUST, ROOT, require_trust
from tools.build_update import prepare


START = {"version": "1.0.0-light.14", "schema": 1, "build": "b1694562338215c04d64066fb1a81f3998b39b0b"}
START_FILES = {
    "SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip": "5d46ac4197634338f38511ee9f9f2ad9d3464988aaaaaef67d650501ecd8e321",
    "SCREEN-AXIS-1.0.0-light.14.kiosk-update": "1349168af68e2fcfd6eb27a293058ceaf2cce2177ea6278754fdc74f426b7dd4",
}
REVISION = "2204fc56496941bddb08a2107bce1187e9bd6b3b"
STEPS = (
    ("runtime", "1.0.0-light.15", 1, "62bebe525375922f4bad66c3344ee82c135ec35a4b4a035ecd733573c51bc3bf"),
    ("device-run", "1.0.0-light.16", 2, "8b58b2b6278e3fe1fcc5915576042e6da8a32701edd999951d30795dd442be8c"),
)
HISTORY = ROOT / "build/axis-bridge/c06b"
OUTPUT = ROOT / "build/bridge-candidates"


def predecessor(keys):
    for name, checksum in START_FILES.items():
        path = ROOT / "dist/screen-axis-14" / name
        require(path.resolve() == path and path.is_file() and digest(path) == checksum, "wrong_original_release")
        if path.suffix == ".kiosk-update":
            with open_package(path, keys) as previous:
                require(all(previous.manifest[field] == value for field, value in START.items()), "wrong_original_release")
                previous.transfer()


def candidate(program, key, previous, step):
    _, version, schema, expected = step
    require(program.resolve() == program and program.is_dir(), "missing_historical_runtime")
    names = {path.relative_to(program).as_posix() for path in files(program)}
    identity = {"version": version, "schema": schema, "build": REVISION}
    require(load(program / "_internal/update-release.json") == identity, "wrong_bridge_revision")
    source = {"version": previous["version"], "schema": previous["schema"]}
    manifest = prepare(program, key, [source])
    compatible(manifest, previous)
    require(not manifest_fixture(manifest), "fixture_schema")
    require(names == manifest["files"].keys(), "unexpected_bridge_files")
    require(hashlib.sha256(canonical(manifest)).hexdigest() == expected, "changed_historical_runtime")
    return manifest


def inventory(manifest):
    raw = canonical(manifest)
    return {
        "version": manifest["version"], "schema": manifest["schema"], "build": manifest["build"],
        "sources": manifest["sources"], "bundled_web": STEPS[0][1],
        "program_files": len(manifest["files"]),
        "program_bytes": sum(item["size"] for item in manifest["files"].values()),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(), "manifest_bytes": len(raw),
    }


def inspect(directory, key, *, staged):
    previous = START
    chain = []
    for step in STEPS:
        folder, version, _, _ = step
        program = directory / version / "program" if staged else directory / folder / "Kiosk_v001"
        previous = candidate(program, key, previous, step)
        chain.append(previous)
    return chain


def receipt(directory, manifests):
    return {
        "id": directory.name, "mode": "RELEASE PREPARE", "format": FORMAT,
        "signing": "unsigned", "distributable": False, "original": START, "original_sha256": START_FILES,
        "candidates": [inventory(item) for item in manifests],
        "archived_toolchain": {"python": "3.14.5", "PyInstaller": "6.22.3"},
        "checks": "Original release and both exact format 1 inventories verified. No installation performed.",
        "next": "Require separate approval before signing. See kiosk/updates/README.md for adoption and recovery.",
    }


def check_staged(directory, key, report=None):
    manifests = inspect(directory, key, staged=True)
    names = {"report.json"} if report is None else set()
    for manifest in manifests:
        version = manifest["version"]
        path = directory / version / "manifest.json"
        raw = canonical(manifest)
        require(safe_node(path).st_size == len(raw) and path.read_bytes() == raw, "changed_bridge_manifest")
        names.add(version + "/manifest.json")
        names.update(version + "/program/" + name for name in manifest["files"])
    require({path.relative_to(directory).as_posix() for path in files(directory)} == names, "unexpected_bridge_files")
    if report is None:
        report = load(directory / "report.json")
    require(isinstance(report, dict) and all(report.get(k) == v for k, v in receipt(directory, manifests).items()),
            "changed_bridge_report")


def prepare_bridge():
    keys = require_trust(RELEASE_TRUST, "release")
    key = next(iter(keys))
    predecessor(keys)
    manifests = inspect(HISTORY, key, staged=False)
    directory = OUTPUT / uuid4().hex
    require(directory.resolve() == directory, "unsafe_bridge_destination")
    report = {
        **receipt(directory, manifests), "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "preparation_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "preparation_edits": bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--", "tools", "kiosk"], cwd=ROOT)),
    }
    directory.mkdir(parents=True)
    ensure_space(directory, sum(item["program_bytes"] for item in report["candidates"]) + 32 * 1024**2)
    for folder, version, _, _ in STEPS:
        snapshot_program(HISTORY / folder / "Kiosk_v001", directory / version / "program", lambda: None)
    for manifest in manifests:
        with (directory / manifest["version"] / "manifest.json").open("xb") as target:
            target.write(canonical(manifest))
    check_staged(directory, key, report)
    with (directory / "report.json").open("xb") as target:
        target.write(canonical(report))
    return directory


def main():
    parser = argparse.ArgumentParser(description="Prepare the archived .14 to .16 bridge without signing.")
    parser.add_argument("--verify", metavar="ID", help="Recheck the original release and a prepared run.")
    args = parser.parse_args()
    try:
        if args.verify is None:
            directory = prepare_bridge()
        else:
            require(valid_id(args.verify, HEX), "invalid_run_id")
            directory = OUTPUT / args.verify
            keys = require_trust(RELEASE_TRUST, "release")
            predecessor(keys)
            check_staged(directory, next(iter(keys)))
    except (OSError, ValueError, UpdateError, subprocess.SubprocessError, KeyError) as error:
        parser.exit(1, f"Переход не подготовлен ({error}). Проверьте архивы .14 и c06b по kiosk/updates/README.md.\n")
    print("Проверены неподписанные манифесты .15 и .16. Распространение запрещено.", directory)


if __name__ == "__main__":
    main()
