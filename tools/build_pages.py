import argparse
import tempfile
from pathlib import Path

from kiosk.app import create_app
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, build_pages


def main():
    parser = argparse.ArgumentParser(description="Build reusable SCREEN AXIS display pages")
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", default=BUNDLED_WEB_VERSION)
    parser.add_argument("--controls", type=Path)
    args = parser.parse_args()
    render(args.output, args.version, args.controls.read_bytes() if args.controls else None)


def render(output, version, controls=None):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        app = create_app({
            "BASE_DIR": root, "INSTANCE_DIR": root / "instance", "DATABASE_PATH": root / "instance" / "test.sqlite",
            "PUBLIC_UPLOAD_DIR": root / "static" / "uploads", "PRIVATE_UPLOAD_DIR": root / "instance" / "uploads",
            "STATIC_FOLDER": root / "static",
        })
        return build_pages(app, output, version, controls)


if __name__ == "__main__":
    main()
