import os
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from kiosk.core.branding import PRODUCT_NAME
from kiosk.updates.data import database_path, snapshot_program
from kiosk.updates.package import validate_keys
from kiosk.updates.platform import Busy, file_lock, launcher_process
from kiosk.updates.signature import verify
from kiosk.updates.storage import (
    CLI, ENTRY, ROOT_ENV, SLOT_ENV, TRIAL_ENV, RESUME_ENV, TRUST_ENV, Installation, UpdateError,
    canonical, load, require, safe_node, write,
)


PROOF_PREFIX = b"KioskLight-PFX-Proof"


def seed(installation):
    if installation.active_path.exists():
        return installation.active()
    source = installation.root / "seed"
    release = load(source / "_internal/update-release.json")
    identifier = uuid.uuid4().hex
    target = installation.slot(identifier)
    target.mkdir()
    snapshot_program(source, target / "program", lambda: None)
    (target / "data").mkdir()
    release["slot"] = identifier
    installation.commit(release)
    return installation.active()


def recover(installation, active):
    if not installation.intent.exists():
        return {}
    intent = load(installation.intent)
    if intent["target"] == active["slot"]:
        state = "installed"
    else:
        require(intent["previous"] == active["slot"], "recovery_pointer_mismatch")
        state = "restored"
    try:
        report = load(installation.history)
    except (OSError, ValueError, UpdateError):
        report = {}
    if report.get("state") not in ("installed", "restored", "cancelled", "failed") or report.get("id") != intent["id"]:
        report.update({"id": intent["id"], "state": state, "reason": "interrupted", "active": active["version"]})
        write(installation.history, report)
    return {RESUME_ENV: "running" if intent["running"] else "stopped"}


def acknowledge_resume(installation):
    if RESUME_ENV in os.environ and installation is not None:
        installation.intent.unlink(missing_ok=True)
        os.environ.pop(RESUME_ENV, None)


def message(reason):
    if sys.stderr:
        print(f"{PRODUCT_NAME}: {reason}", file=sys.stderr)
    elif os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, str(reason), PRODUCT_NAME, 0x30)


def start(root, arguments, console):
    installation = Installation(root)
    resource = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else installation.root
    keys = validate_keys(load(resource / "update-trust.json"))
    if arguments[:1] == ["--verify-release-proof"]:
        require(console and len(arguments) == 4, "invalid_release_proof_arguments")
        key = keys.get(arguments[1])
        require(key is not None, "untrusted_signing_key")
        with Path(arguments[2]).open("rb") as challenge, Path(arguments[3]).open("rb") as signature:
            length = len(PROOF_PREFIX) + 32
            data = challenge.read(length + 1)
            require(len(data) == length and data.startswith(PROOF_PREFIX), "invalid_release_proof")
            verify(key, data, signature.read(513))
        print(f"Verified release key {arguments[1]}")
        return 0
    trust = canonical(keys).decode("ascii")
    if arguments[:1] in (["--repair-update"], ["--repair-installation"]):
        require(console and len(arguments) == (2 if arguments[0] == "--repair-update" else 3),
                "invalid_repair_arguments")
        if arguments[0] == "--repair-installation":
            installation = Installation(Path(arguments[1]).resolve(strict=True))
        os.environ[TRUST_ENV] = trust
        from kiosk.updates.operations import repair_installation

        return repair_installation(installation, Path(arguments[-1]).resolve(strict=True))
    installation.initialize()
    from contextlib import ExitStack

    with ExitStack() as lease:
        importing = arguments[:1] in (["--import-legacy"], ["--restore-copy"])
        with file_lock(installation.gate):
            selected = seed(installation)
            require(not importing or not database_path(installation.data(selected["slot"])).exists(),
                    "target_installation_not_empty")
            extra = recover(installation, selected) if not importing else {}
            if not importing:
                lease.enter_context(file_lock(installation.lease, shared=True))
            env = installation.environment(selected["slot"], **{TRUST_ENV: trust, **extra})
            executable = installation.program(selected["slot"]) / (CLI if console else ENTRY)
            safe_node(executable)
            process = launcher_process([str(executable), *arguments], env=env, console=console)
        return process.wait()


def main():
    try:
        return start(Path(sys.executable).parent, sys.argv[1:], Path(sys.executable).name.lower() == CLI.lower())
    except Busy:
        message("Идёт обновление этой установки. Дождитесь результата во вкладке «Обновления».")
    except (OSError, ValueError, UpdateError) as error:
        reason = str(error) if isinstance(error, UpdateError) else type(error).__name__
        message(f"Не удалось открыть установку {PRODUCT_NAME}. Код: {reason}. Проверьте папку store и отчёт обновления.")
    return 1


@contextmanager
def runtime_access(arguments):
    if not getattr(sys, "frozen", False):
        yield
        return
    root = os.environ.get(ROOT_ENV)
    if root is None:
        require(Path(sys.executable).parent.name not in ("program", "seed"), "start_from_installation_entry")
        yield
        return
    installation = Installation(root)
    slot = os.environ.get(SLOT_ENV)
    program = installation.program(slot)
    require(Path(sys.executable).resolve().parent == program, "wrong_runtime_program")
    command = arguments[0] if arguments else ""
    trial = os.environ.get(TRIAL_ENV)
    if trial:
        require((trial, command) in {("probe", "--launcher-worker"), ("migration", "--update-migrate"),
                                     ("window", "--launcher-window-probe")}
                and slot != installation.active()["slot"], "invalid_trial_launch")
        yield
    elif command in ("--update-worker", "--import-legacy", "--restore-copy"):
        yield
    else:
        with file_lock(installation.lease, shared=True):
            require(slot == installation.active()["slot"], "inactive_runtime")
            yield
