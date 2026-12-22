import argparse
from pathlib import Path
from zipfile import ZipFile

from kiosk.updates.bundle import BUNDLE_FORMAT, Delivery, validate_bundle
from kiosk.updates.package import PRODUCT, open_package, validate_keys
from kiosk.updates.signature import verify
from kiosk.updates.storage import canonical, digest, load


def prepare(specification, key):
    parts = {}
    for name, item in specification.items():
        path = Path(item["path"])
        parts[name] = {"version": item["version"], "requires": item["requires"],
                       "size": path.stat().st_size, "sha256": digest(path)}
    manifest = {"format": BUNDLE_FORMAT, "product": PRODUCT, "key": key, "parts": parts}
    validate_bundle(manifest)
    return manifest


def pack(specification, manifest, signature, keys, output):
    raw = canonical(manifest)
    verify(keys[manifest["key"]], raw, signature)
    if prepare(specification, manifest["key"]) != manifest:
        raise ValueError("The components changed after signing.")
    with ZipFile(output, "x") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sig", signature)
        for name, item in specification.items():
            archive.write(item["path"], "parts/" + name)
    with open_package(output, keys, reader=Delivery) as delivery:
        delivery.transfer()


def main():
    parser = argparse.ArgumentParser(description="Build a signed SCREEN AXIS component bundle.")
    commands = parser.add_subparsers(dest="command", required=True)
    manifest = commands.add_parser("manifest")
    manifest.add_argument("specification", type=Path)
    manifest.add_argument("key")
    manifest.add_argument("output", type=Path)
    package = commands.add_parser("pack")
    for name in ("specification", "manifest", "signature", "trust", "output"):
        package.add_argument(name, type=Path)
    args = parser.parse_args()
    specification = load(args.specification)
    if args.command == "manifest":
        args.output.write_bytes(canonical(prepare(specification, args.key)))
    else:
        pack(specification, load(args.manifest), args.signature.read_bytes(), validate_keys(load(args.trust)), args.output)


if __name__ == "__main__":
    main()
