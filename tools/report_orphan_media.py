import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from kiosk.core.media import orphan_media


def report(root):
    root = root.resolve()
    instance = root / "instance"
    config = {
        "BASE_DIR": root,
        "PRIVATE_UPLOAD_DIR": instance / "uploads",
        "PUBLIC_UPLOAD_DIR": root / "kiosk" / "static" / "uploads",
    }
    database_uri = (instance / "kiosk.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database_uri, uri=True)) as database:
        paths = orphan_media(database, config)
    remaining = [path.relative_to(root).as_posix() for path in paths]
    return {"count": len(remaining), "candidates": remaining}


def main(argv=None):
    parser = argparse.ArgumentParser(description="List unreferenced generated media in a stopped Kiosk installation copy.")
    parser.add_argument("installation", type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(report(args.installation), indent=2))
    except (OSError, sqlite3.Error):
        parser.exit(1, "Could not read the installation database or media directories.\n")


if __name__ == "__main__":
    main()
