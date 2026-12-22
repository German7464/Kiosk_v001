import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.updates.data import program_files
from kiosk.updates.package import FORMAT, PLATFORM, PRODUCT, open_package, validate_keys, validate_manifest
from kiosk.updates.storage import CLI, ENTRY, canonical, digest, load
from kiosk.updates.signature import verify


def prepare(program, key, sources):
    release = load(program / "_internal/update-release.json")
    manifest = {"format": FORMAT, "product": PRODUCT, "platform": PLATFORM, "key": key,
                **release, "sources": sources, "files": {
                    path.relative_to(program).as_posix(): {"sha256": digest(path), "size": path.stat().st_size}
                    for path in program_files(program)
                }}
    validate_manifest(manifest)
    return manifest


def pack(program, manifest_path, signature_path, trust_path, output):
    raw = manifest_path.read_bytes()
    signature = signature_path.read_bytes()
    manifest = load(manifest_path)
    keys = load(trust_path)
    verify(keys[manifest["key"]], raw, signature)
    if prepare(program, manifest["key"], manifest["sources"]) != manifest:
        raise ValueError("The program changed after the manifest was signed.")
    with ZipFile(output, "x", ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sig", signature)
        for name in sorted(manifest["files"]):
            archive.write(program / name, "program/" + name)
    with open_package(output, keys) as candidate:
        candidate.transfer()


def build(version, identity, schema, runtime_out, work, home=None, trust=None, *, devices=False):
    if (runtime_out / "Kiosk_v001").exists() or home is not None and home.exists():
        raise ValueError("Choose new build destinations.")
    env = {**os.environ, "KIOSK_BUILD_ID": identity, "KIOSK_RELEASE_VERSION": version,
           "KIOSK_RELEASE_SCHEMA": str(schema)}
    if devices and schema != 2:
        raise ValueError("Device storage requires schema 2.")
    env["KIOSK_DEVICE_SCHEMA"] = "1" if devices else "0"
    env["KIOSK_TEST_MIGRATIONS"] = "1" if schema != 1 and not devices else "0"
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm"]
    subprocess.run([*command, "--distpath", str(runtime_out), "--workpath", str(work / "runtime"), "Kiosk_v001.spec"],
                   check=True, env=env)
    if home is not None:
        if (schema != 1 and not devices) or trust is None or not load(trust):
            raise ValueError("Initial installations require a supported schema and a nonempty public trust store.")
        anchor = work / "trust" / "update-trust.json"
        anchor.parent.mkdir(parents=True, exist_ok=True)
        anchor.write_bytes(canonical(validate_keys(load(trust))))
        env["KIOSK_EMBEDDED_TRUST_FILE"] = str(anchor.resolve())
        home.mkdir(parents=True)
        subprocess.run([*command, "--distpath", str(home), "--workpath", str(work / "entry"), "tools/KioskUpdateEntry.spec"],
                       check=True, env=env)
        for executable in (ENTRY, CLI):
            if not (home / executable).is_file():
                raise RuntimeError("The permanent entry was not built.")
        shutil.copytree(runtime_out / "Kiosk_v001", home / "seed")
        shutil.copyfile(anchor, home / "update-trust.json")


def parse_source(value):
    version, schema = value.rsplit(":", 1)
    return {"version": version, "schema": int(schema)}


def main():
    parser = argparse.ArgumentParser(description="Build and assemble offline Kiosk Light releases.")
    commands = parser.add_subparsers(dest="command", required=True)
    compile_command = commands.add_parser("build")
    compile_command.add_argument("--version", required=True)
    compile_command.add_argument("--build-id", required=True)
    storage = compile_command.add_mutually_exclusive_group()
    storage.add_argument("--test-schema", type=int, choices=(1, 2, 3), default=1)
    storage.add_argument("--device-schema", action="store_true")
    compile_command.add_argument("--runtime-out", required=True, type=Path)
    compile_command.add_argument("--work", required=True, type=Path)
    compile_command.add_argument("--installation", type=Path)
    compile_command.add_argument("--trust", type=Path)
    manifest = commands.add_parser("manifest")
    manifest.add_argument("program", type=Path)
    manifest.add_argument("key")
    manifest.add_argument("output", type=Path)
    manifest.add_argument("--from", dest="sources", type=parse_source, action="append", required=True)
    package = commands.add_parser("pack")
    for argument in ("program", "manifest", "signature", "trust", "output"):
        package.add_argument(argument, type=Path)
    args = parser.parse_args()
    if args.command == "build":
        build(args.version, args.build_id, 2 if args.device_schema else args.test_schema, args.runtime_out, args.work,
              args.installation, args.trust, devices=args.device_schema)
    elif args.command == "manifest":
        args.output.write_bytes(canonical(prepare(args.program, args.key, args.sources)))
    else:
        pack(args.program, args.manifest, args.signature, args.trust, args.output)


if __name__ == "__main__":
    main()
