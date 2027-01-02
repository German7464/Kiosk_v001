import io
import msvcrt
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import uuid
import zipfile


ROOT = Path(os.environ["LOCALAPPDATA"]) / "ScreenAxisDev"
LAB = ROOT.parent / "Panel816a01/ScreenAxis"
SOURCE = ROOT / "source"
DATA = ROOT / "profile"
MANIFEST = ROOT / "success.json"
PENDING = ROOT / "pending.json"
TASK = "ScreenAxisDev"
PC = os.environ["COMPUTERNAME"]


def report(**info):
    print(json.dumps(info), flush=True)


def ps(code):
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                             "$ErrorActionPreference='Stop';$root=$env:LOCALAPPDATA+'\\ScreenAxisDev';" + code],
                            capture_output=True, timeout=30)
    require(result.returncode == 0, "Interactive task or LAB check failed")
    return result.stdout.strip()


def configure():
    require(not ps("Get-Process ScreenAxis -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id;exit 0"),
            "Close LAB on this guest before setup")
    for source, folder in [(LAB / "_internal/display-lab", ROOT / "resources"), (LAB / "ScreenAxisData", DATA)]:
        if not folder.exists():
            require(not (ROOT / "device").exists(), "Missing retained DEV profile")
            require(source.is_dir() and source.resolve() == source, "Missing LAB installation")
            stage = ROOT / uuid.uuid4().hex
            for path in source.rglob("*"):
                require(path.resolve() == path, "Linked LAB file")
            shutil.copytree(source, stage)
            for path in source.rglob("*"):
                if path.is_file():
                    require(checksum(path.read_bytes()) == checksum((stage / path.relative_to(source)).read_bytes()),
                            "Profile changed during import")
            stage.rename(folder)
    ps(r"""
    $exe="$root\python\pythonw.exe"
    $argsDev='-I -B "'+$root+'\source\tools\dev\launch.py"'
    $task=Get-ScheduledTask -TaskName ScreenAxisDev -ErrorAction SilentlyContinue
    if ($task) {
        if ($task.Actions.Execute -ne $exe -or $task.Actions.Arguments -ne $argsDev) {throw 'task conflict'}
    } else {
        $action=New-ScheduledTaskAction -Execute $exe -Argument $argsDev -WorkingDirectory $root
        $user=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        Register-ScheduledTask -TaskName ScreenAxisDev -Principal $user -Action $action -Settings $settings |Out-Null
    }
    """)


def profile():
    from kiosk.device_transport.identity import machine_binding
    from kiosk.device_transport import DeviceClient
    from kiosk.updates.storage import Installation
    from kiosk.updates.migrations import validate_schema

    role = read(DATA / "screen.json", {}).get("role")
    require(role == ("combined" if PC == "PC4" else "display"), "Unexpected role or missing profile")
    folder = DATA / checksum(machine_binding())[:32]
    selected = read(folder / "selected.json")
    require(selected and re.fullmatch("[a-f0-9]{32}", selected), "No selected device")
    client = DeviceClient(folder / selected, timeout=2)
    require(client.profile, "Device not approved")
    device = checksum(client.profile["device_id"].encode())
    if PC == "PC4":
        site = Installation(DATA / "site")
        active = site.active()
        require(active["schema"] == 2, "Incompatible migration")
        data = site.data(active["slot"])
        validate_schema(data, 2, fixture=False)
        require((site.state / "identity/server.dpapi").is_file(), "Missing site identity")
        with sqlite3.connect((data / "instance/kiosk.sqlite").as_uri() + "?mode=ro", uri=True) as db:
            report(counts={name: db.execute("SELECT COUNT(*) FROM " + name).fetchone()[0]
                           for name in ("users", "events", "devices", "device_groups")})
    marker = ROOT / "device"
    if not marker.exists():
        require(not MANIFEST.exists(), "Missing identity reference")
        marker.write_text(device)
    require(marker.read_text() == device, "Device changed")
    return client, device


def running():
    with (ROOT / "process.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        return False


def state():
    path = ROOT / "state.json"
    if running() and path.exists() and time.time() - path.stat().st_mtime < 4:
        try:
            return read(path, {})
        except PermissionError:
            return {}
    return {}


def stop():
    if running():
        info = state()
        require(info and not info["busy"], "Busy: close editor, active form or protected display first")
        signal = ROOT / "stop"
        signal.write_text(str(info["pid"]))
        try:
            until = time.monotonic() + 15
            while running():
                require(time.monotonic() < until, "Graceful exit blocked")
                time.sleep(.08)
        finally:
            signal.unlink(missing_ok=True)


def ready(version, client, device, timeout):
    deadline = time.monotonic() + timeout
    error = "Window not ready: check interactive logon and logs"
    while True:
        info = state()
        if info and info["window"] and info["configured"] and info["device"] == device and info["version"] == version:
            if PC == "PC5" or info["server"]:
                try:
                    remote = client._status()
                    require(remote["device_id"] == client.profile["device_id"] and
                            remote["server_id"] == client.profile["server_id"], "Wrong peer")
                    if not info["display"] or info["online"]:
                        return info
                    error = "Waiting for verified playback sync"
                except Exception as exc:
                    error = "Server status: " + type(exc).__name__ + " " + str(getattr(exc, "code", ""))
        require(time.monotonic() < deadline, error)
        time.sleep(.18)


def apply(source, wanted, old, pending, send, remove, blob, live):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        require(archive.namelist() == send, "Payload list mismatch")
        payload = {name: archive.read(name) for name in send}
        require(all(checksum(data) == wanted[name] for name, data in payload.items()), "Payload mismatch")
    report(stage="received")
    if not live:
        stop()
        report(stage="stopped")
    save(PENDING, pending | {name: wanted[name] for name in send})
    for name in remove:
        path = checked(source, name)
        require(checksum(path.read_bytes()) in {old.get(name), pending.get(name)}, "Deletion conflict")
        path.unlink()
    for name, data in payload.items():
        path = checked(source, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as temp:
            temp.write(data)
        Path(temp.name).replace(path)
    require(plan(source, old, read(PENDING), wanted, False) == ([], []), "Verification failed")


def main():
    request = json.loads(sys.stdin.buffer.readline())
    require(Path(sys.executable).resolve() == ROOT / "python/python.exe", "Wrong DEV runtime")
    require(PC == request["pc"] == (ROOT / "owner").read_text().strip(), "Guest identity mismatch")
    for path in (ROOT, SOURCE, DATA, ROOT / "resources", ROOT / "python", MANIFEST, PENDING, ROOT / "stop"):
        require(path.resolve() == path and not path.is_junction() and not path.is_symlink(), "Unsafe DEV path")
    action = request["action"]
    if action == "logs":
        return execute(action, request)
    with (ROOT / "command.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("DEV command already running") from None
        execute(action, request)


def component(name):
    if name.startswith("kiosk/windows_client/"):
        return "windows"
    if name.startswith("kiosk/features/"):
        return "server"
    if name.startswith("kiosk/translations/"):
        return "translation"
    if name.startswith(("kiosk/static/", "kiosk/templates/")):
        return "interface"
    return "shared"


def execute(action, request):
    if action == "stop":
        stop()
        return report(result="stopped")
    if action == "logs":
        log = ROOT / "events.log"
        return report(result="logs", events=log.read_text().splitlines()[-15:] if log.exists() else [])
    require((ROOT / "python/pin").read_text().strip() == request["pin"], "Review dependency changes")
    if action == "setup":
        configure()
    if action != "status" and not running():
        lab = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ScreenAxis.exe", "/NH"], capture_output=True)
        require(lab.returncode == 0 and b"screenaxis.exe" not in lab.stdout.lower(), "Close LAB before DEV start")
    old, pending = read(MANIFEST, {}), read(PENDING, {})
    deploying = action in ("setup", "deploy")
    wanted = request["files"] if deploying or action == "status" else old
    require(wanted and (DATA / "screen.json").exists(), "Run setup first")
    version = checksum(json.dumps(wanted, sort_keys=True).encode())
    send, remove = plan(SOURCE, old, pending, wanted, request["full"])
    changed = bool(send or remove or wanted != old or pending)
    if action == "status":
        info = state()
        report(running=running(), visible=info.get("window", []), busy=info.get("busy"), changes=len(send) + len(remove))
    live = False
    if deploying:
        if old:
            for name in ("kiosk/updates/migrations.py", "kiosk/updates/device_schema.py", "kiosk/database.py"):
                require(wanted.get(name) == old.get(name), "Review schema compatibility before deployment: " + name)
        if changed:
            with zipfile.ZipFile(ROOT / "resources/baseline.kiosk-update") as package:
                with zipfile.ZipFile(io.BytesIO(package.read("parts/pages"))) as pages:
                    require(checksum(pages.read("web.json")) == request["pages"],
                            "Signed display differs: prepare compatible signed LAB resources before deploy")
        report(send=send, removed=len(remove), components=sorted({component(name) for name in send + remove}))
        if send or remove:
            length = int(sys.stdin.buffer.readline())
            blob = sys.stdin.buffer.read(length)
            info = state()
            live = (not pending and not request["full"] and live_assets(send + remove)
                    and info.get("busy") is False and info["version"] == checksum(json.dumps(old, sort_keys=True).encode()))
            apply(SOURCE, wanted, old, pending, send, remove, blob, live)
            if live:
                save(ROOT / "refresh.json", dict(pid=info["pid"], before=info["version"], after=version))
                (ROOT / "revision").write_text(version)
                report(stage="refresh")
    else:
        require(not changed, f"Out of sync: {len(send)} changed, {len(remove)} obsolete, run deploy")
    report(stage="verified")
    sys.path.insert(0, str(SOURCE))
    client, device = profile()
    if action == "status" and not running():
        return report(result="stopped", healthy=False)
    if action == "restart" or deploying and changed and not live:
        stop()
    started = False
    if not running() and action != "status":
        (ROOT / "revision").write_text(version)
        (ROOT / "state.json").unlink(missing_ok=True)
        for attempt in range(2):
            result = subprocess.run(["schtasks", "/Run", "/TN", TASK], capture_output=True, timeout=8)
            require(result.returncode == 0, "Scheduled launch failed")
            deadline = time.monotonic() + (1 if not attempt else 5)
            while not running() and time.monotonic() < deadline:
                time.sleep(.06)
            if running():
                break
        require(running(), "Task did not start, check interactive sign-in and logs")
        started = True
        report(stage="launched")
    info = ready(version, client, device, 35 if started else 8 if PC == "PC5" else 3)
    if deploying and changed:
        save(MANIFEST, wanted)
        PENDING.unlink(missing_ok=True)
    report(result="started" if started else "refreshed" if live else "healthy", version=version[:12], window=info["window"],
           server=info["server"], connected=True, device="same", busy=info["busy"], mode=client.profile["mode"])


try:
    main()
except Exception as exc:
    frame = traceback.extract_tb(exc.__traceback__)[-1]
    reason = str(exc) if type(exc) is RuntimeError else type(exc).__name__ + " " + str(getattr(exc, "code", ""))
    origin = traceback.extract_tb(exc.__traceback__)
    line = next((f.lineno for f in reversed(origin) if f.filename == "<string>" and f.name != "require"), 0)
    report(error=f"{reason} ({Path(frame.filename).name}:{frame.lineno}, controller {line})")
    sys.exit(1)
