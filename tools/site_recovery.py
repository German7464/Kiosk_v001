import argparse
import getpass
import os
import sqlite3
import sys
import warnings
from pathlib import Path

from kiosk.config import Config
from kiosk.device_transport import TransportError
from kiosk.device_transport.backup import create_backup
from kiosk.device_transport.recovery import restore_site, transfer_approval
from kiosk.updates.package import validate_keys
from kiosk.updates.storage import TRUST_ENV, UpdateError, canonical, load, require, safe_node
from kiosk.windows_client.site import ScreenSite


def hidden(prompt):
    require(sys.stdin.isatty(), "interactive_terminal_required")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def new_secret(prompt):
    first = hidden(prompt)
    require(first == hidden("Repeat to confirm: "), "password_mismatch")
    return first


def owner():
    return {"username": input("Site owner: ").strip(), "password": hidden("Owner password: ")}


def stopped_machine(challenge):
    print("Keep the original server stopped. Request transfer approval there with this challenge.")
    print(challenge, flush=True)
    path = Path(input("Approval file: ").strip().strip('"'))
    require(safe_node(path).st_size <= 16 * 1024**2, "invalid_transfer_approval")
    return load(path)


def open_site(path, resources):
    for relative in ("display-site.json", "store/active.json", "store/identity/server.dpapi"):
        safe_node(path / relative)
    return ScreenSite(path, resources)


def run(options):
    resources = options.resources
    if getattr(sys, "frozen", False):
        resources = Config.RESOURCE_DIR / "display-lab"
        os.environ[TRUST_ENV] = canonical(validate_keys(load(resources / "update-trust.json"))).decode("ascii")
    require(resources is not None, "matching_resources_required")
    command = options.command
    if command == "adopt-managed":
        from kiosk.windows_client.bridge import adopt_managed

        adopt_managed(options.source, options.site, resources, **owner())
        print("Copied the verified site. Keep the old server stopped. Use the existing owner during setup.")
        return
    if command in ("restore", "recover-isolated"):
        passphrase = hidden("Backup passphrase: ")
        if command == "recover-isolated":
            print("This creates a new identity, revokes old devices, hides publications and suspends staff access.")
            secret = new_secret("New owner password: ")
            require(secret != passphrase, "separate_backup_password_required")
            restore_site(options.archive, passphrase, options.site, resources, new_owner_password=secret)
        else:
            restore_site(options.archive, passphrase, options.site, resources, approval=stopped_machine)
        print("Restored an independent site. Review it before starting service.")
        return
    site = open_site(options.site, resources)
    if command == "status":
        print(load(site.backups.status) if site.backups.status.exists() else "No schedule configured.")
        return
    credentials = owner()
    if command == "approve":
        receipt = transfer_approval(site, options.challenge, **credentials)
        with options.output.open("xb") as stream:
            stream.write(canonical(receipt))
        print("Transfer approval written. Keep the original site stopped.")
    elif command == "disable":
        site.backups.disable(**credentials)
        print("Backup schedule disabled.")
    else:
        passphrase = new_secret("Separate backup passphrase: ")
        if command == "create":
            result = create_backup(site, options.folder, passphrase, **credentials)
            print("Verified", result)
        else:
            site.backups.configure(options.folder, passphrase, options.hours, **credentials)
            print("Schedule saved. The running site checks the schedule once a minute.")


def main():
    parser = argparse.ArgumentParser(description="Manage encrypted SCREEN AXIS site backups and offline recovery.")
    parser.add_argument("--site", type=Path, required=True, help="Site directory or a new destination for recovery.")
    if not getattr(sys, "frozen", False):
        parser.add_argument("--resources", type=Path, required=True, help="Matching display-lab resources.")
    else:
        parser.set_defaults(resources=None)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create").add_argument("folder", type=Path)
    schedule = commands.add_parser("schedule")
    schedule.add_argument("folder", type=Path)
    schedule.add_argument("--hours", type=int, default=24)
    commands.add_parser("disable")
    commands.add_parser("status")
    bridge = commands.add_parser("adopt-managed", help="Import a stopped managed .16 installation before device setup.")
    bridge.add_argument("source", type=Path)
    approve = commands.add_parser("approve")
    approve.add_argument("challenge")
    approve.add_argument("output", type=Path)
    for action in ("restore", "recover-isolated"):
        commands.add_parser(action).add_argument("archive", type=Path)
    try:
        run(parser.parse_args())
    except (UpdateError, TransportError) as error:
        print("Stopped.", str(error), file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, RuntimeError, getpass.GetPassWarning) as error:
        print("Check the installation, destination and recovery inputs.", type(error).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
