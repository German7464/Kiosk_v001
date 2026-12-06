import argparse
import sys
from pathlib import Path

from kiosk.config import Config
from kiosk.server import reset_admin_password_command, run_waitress_with_launcher, setup_admin_command


def build_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument("--launcher", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=Config.SERVER_PORT)
    parser.add_argument("--no-client", action="store_true")
    open_group = parser.add_mutually_exclusive_group()
    open_group.add_argument("--open-kiosk", action="store_true")
    open_group.add_argument("--open-tv", action="store_true")
    credential_group = parser.add_mutually_exclusive_group()
    credential_group.add_argument("--reset-admin-password", action="store_true")
    credential_group.add_argument("--setup-admin", action="store_true")
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    from kiosk.updates.bootstrap import runtime_access, message
    from kiosk.updates.platform import Busy
    from kiosk.updates.storage import UpdateError

    try:
        with runtime_access(arguments):
            return dispatch(arguments)
    except (Busy, UpdateError) as error:
        message(str(error))
        return 2


def dispatch(arguments):
    frozen = getattr(sys, "frozen", False)
    windowed = frozen and Path(sys.executable).stem.lower() == "kiosk_v001"

    if arguments[:1] in (["--update-worker"], ["--update-migrate"], ["--import-legacy"], ["--restore-copy"]):
        from kiosk.updates.operations import dispatch_update

        return dispatch_update(arguments)

    if arguments[:1] == ["--launcher-worker"]:
        from kiosk.launcher.service import worker

        return worker(*arguments[1:])

    if arguments == ["--launcher-window-probe"]:
        from kiosk.launcher.window import probe_window

        return probe_window()

    if (windowed and not arguments) or arguments == ["--launcher"]:
        from kiosk.launcher.window import launch

        return launch()

    if windowed:
        from kiosk.launcher.windows import attach_cli_console

        attach_cli_console()

    args = parse_args(arguments)

    if args.reset_admin_password:
        return reset_admin_password_command()

    if args.setup_admin:
        return setup_admin_command()

    if args.open_kiosk:
        return run_waitress_with_launcher(host=args.host, port=args.port, path="/kiosk", auto_launch=not args.no_client)

    if args.open_tv:
        return run_waitress_with_launcher(host=args.host, port=args.port, path="/tv", auto_launch=not args.no_client)

    return run_waitress_with_launcher(host=args.host, port=args.port, path="/kiosk", auto_launch=not args.no_client)


if __name__ == "__main__":
    sys.exit(main())
