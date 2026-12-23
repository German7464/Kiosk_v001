import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.updates.bundle import BUNDLE_FORMAT, Delivery, validate_bundle
from kiosk.updates.package import PLATFORM, PRODUCT, open_package, validate_keys
from kiosk.updates.signature import verify
from kiosk.updates.storage import canonical, digest, load, require, safe_node, version_order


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


def site_server(runtime, output, sources):
    from kiosk.windows_client.runtime_package import RELEASE, TRUST
    from tools.clean_inventory import check_runtime

    inventory = check_runtime(runtime, load(runtime / TRUST), load(runtime / RELEASE))
    pack_site(runtime, output, sources, inventory)


def pack_site(runtime, output, sources, inventory):
    from kiosk.windows_client.installation import REQUIRED
    from kiosk.windows_client.runtime_package import RELEASE
    from kiosk.windows_client.site_update import CONTRACT

    version = version_order(load(runtime / RELEASE)["version"])
    require(sources and all(version_order(item) < version for item in sources), "unsupported_source_release")
    contract = {"schema": 2, "platform": PLATFORM, "sources": sorted(set(sources))}
    with ZipFile(output, "x", ZIP_DEFLATED) as archive:
        for relative, expected in sorted(inventory.items()):
            path = runtime / relative
            safe_node(path)
            require(path.resolve() == path.absolute() and path.is_file() and digest(path) == expected, "changed_runtime")
            name = relative.as_posix()
            require((name == "ScreenAxis.exe" or name.split("/")[0] == "_internal") and name != CONTRACT,
                    "unexpected_runtime_data")
            archive.write(path, name)
        require(REQUIRED.issubset(archive.namelist()), "missing_runtime")
        archive.writestr(CONTRACT, canonical(contract))


def main():
    parser = argparse.ArgumentParser(description="Build a signed SCREEN AXIS component bundle.")
    commands = parser.add_subparsers(dest="command", required=True)
    site = commands.add_parser("site-server")
    site.add_argument("runtime", type=Path)
    site.add_argument("output", type=Path)
    site.add_argument("--from", action="append", required=True, dest="sources")
    manifest = commands.add_parser("manifest")
    manifest.add_argument("specification", type=Path)
    manifest.add_argument("key")
    manifest.add_argument("output", type=Path)
    package = commands.add_parser("pack")
    for name in ("specification", "manifest", "signature", "trust", "output"):
        package.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.command == "site-server":
        return site_server(args.runtime, args.output, args.sources)
    specification = load(args.specification)
    if args.command == "manifest":
        args.output.write_bytes(canonical(prepare(specification, args.key)))
    else:
        pack(specification, load(args.manifest), args.signature.read_bytes(), validate_keys(load(args.trust)), args.output)


if __name__ == "__main__":
    main()
