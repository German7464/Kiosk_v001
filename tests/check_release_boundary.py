import argparse
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from tools import build_runner


PRIVATE_OPERATIONS = (
    "tools.android_key.location", "tools.android_key.inspect", "tools.build_lab_identity.create",
    "tools.build_lab_identity.resume", "tools.build_steps.sign_lab", "android.build.sign",
    "android.variants.lab_certificate", "tools.build_steps.Steps.inner", "tools.build_steps.Steps.outer",
)


def guard(directory, blocked):
    def audit(event, args):
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0]))
            if path.name == "session.key" and path.parent.name == "instance" and path.resolve().is_relative_to(directory):
                return
            if (path.suffix.lower() in {".pfx", ".p12", ".keystore", ".jks", ".key"}
                    or path.name.lower() == "signing.txt" or "screenaxissigning" in str(path).lower()):
                blocked.append("private file")
                raise PermissionError("Unexpected identity access")
        if event == "subprocess.Popen":
            command = str(args[1]).lower()
            if any(name in command for name in ("keytool", "sign_update", "android_key", "apksigner", "cert:\\",
                                                 "powershell", "pwsh", "androidkeycheck")):
                blocked.append("signing process")
                raise PermissionError("Unexpected signing process")

    return audit


def main():
    parser = argparse.ArgumentParser(description="Review unsigned SCREEN AXIS inputs without private signing operations")
    parser.add_argument("installation")
    parser.add_argument("update")
    args = parser.parse_args()
    blocked = []
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(tempfile, "tempdir", str(temp)))
        private = [stack.enter_context(patch(name, side_effect=AssertionError)) for name in PRIVATE_OPERATIONS]
        sys.addaudithook(guard(temp, blocked))
        with redirect_stdout(StringIO()):
            codes = [
                build_runner.main(["release", "--batch", "--finish", args.installation]),
                build_runner.main(["update", "--batch", "--mode", "release", "--finish", args.update,
                                   "--base", args.installation]),
            ]
        if blocked or any(action.called for action in private) or codes != [2, 2]:
            raise SystemExit(f"Review failed. Exit codes {codes}, blocked operations {len(blocked)}.")
        print("Both reviews await signing. No private signing files or signing processes requested.")


if __name__ == "__main__":
    main()
