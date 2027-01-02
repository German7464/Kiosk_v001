import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import runtime


ROOT = runtime.ROOT
LOCAL = Path(os.environ["LOCALAPPDATA"]) / "ScreenAxisDev"
OPTIONS = ["-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
           "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]


def powershell(target, pc, code):
    script = ("$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';"
              f"if($env:COMPUTERNAME -ne '{pc}'){{throw 'identity mismatch'}};"
              "$root=Join-Path $env:LOCALAPPDATA 'ScreenAxisDev';" + code)
    encoded = base64.b64encode(script.encode("utf-16le")).decode()
    result = subprocess.run(["ssh", *OPTIONS, target, "powershell -NoProfile -NonInteractive -EncodedCommand " + encoded],
                            capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").splitlines()[-1][:250])
    return result.stdout.decode().strip()


def allow_client(target, peer):
    import ipaddress
    address = ipaddress.IPv4Address(peer.split()[2])
    if not address.is_private or address.is_loopback:
        raise RuntimeError("Expected private LAN peer")
    powershell(target, "PC4", rf"""
    $port=(Get-Content "$env:LOCALAPPDATA\Panel816a01\ScreenAxis\ScreenAxisData\screen.json" -Raw | ConvertFrom-Json).port
    $exe="$root\python\pythonw.exe"
    $rule=Get-NetFirewallRule -Name ScreenAxisDevPC5 -ErrorAction SilentlyContinue
    if (!$rule) {{
        New-NetFirewallRule -Name ScreenAxisDevPC5 -DisplayName 'SCREEN AXIS DEV from PC5' -Program $exe -Action Allow -Direction Inbound -Protocol TCP -LocalPort $port -RemoteAddress '{address}' |Out-Null
    }} else {{
        if (($rule | Get-NetFirewallApplicationFilter).Program -ne $exe) {{throw 'rule conflict'}}
        if (($rule | Get-NetFirewallAddressFilter).RemoteAddress -ne '{address}') {{
            Set-NetFirewallRule -Name ScreenAxisDevPC5 -RemoteAddress '{address}' -LocalPort $port
        }}
    }}
    """)

def setup_runtime(pc, target, package, pin):
    token = "axis-" + uuid.uuid4().hex + ".zip"
    state = powershell(target, pc, """
    if (!(Test-Path -LiteralPath $root)) {
        New-Item -ItemType Directory -Path $root | Out-Null
        Set-Content "$root\\owner" $env:COMPUTERNAME
    }
    if ((Get-Item $root).Attributes -band 1024 -or (Get-Content "$root\\owner") -ne $env:COMPUTERNAME) {throw 'unsafe DEV root'}
    if (Test-Path "$root\\python") {Get-Content "$root\\python\\pin"}
    """)
    if state:
        if state != pin:
            raise RuntimeError("Dependency pins changed, review runtime before replacing it")
        return
    subprocess.run(["scp", "-q", *OPTIONS, str(package), target + ":" + token], check=True, timeout=360)
    powershell(target, pc, rf"""
    $zip=Join-Path $env:USERPROFILE '{token}'
    if ((Get-FileHash $zip).Hash -ne '{hashlib.sha256(package.read_bytes()).hexdigest()}') {{throw 'transfer mismatch'}}
    $stage=New-Item -ItemType Directory "$root\{token}.dir"
    tar.exe -xf $zip -C $stage.FullName
    if ($LASTEXITCODE) {{throw 'unpack failed'}}
    & "$stage\python.exe" -I -B -c "import PySide6.QtWebEngineWidgets, cryptography, flask, PIL, cheroot, zeroconf, zxingcpp"
    if ($LASTEXITCODE) {{throw 'runtime check failed'}}
    Set-Content "$stage\pin" '{pin}' -Encoding ascii
    Rename-Item -LiteralPath $stage.FullName -NewName python
    Remove-Item -LiteralPath $zip
    """)


def reference():
    sys.path.insert(0, str(ROOT))
    from kiosk.features.api.pages import BUNDLED_WEB_VERSION
    from kiosk.updates.page_install import render_reference
    from kiosk.updates.storage import canonical

    return hashlib.sha256(canonical(render_reference(BUNDLED_WEB_VERSION, None))).hexdigest()


def session(pc, target, request, pages):
    import io
    import zipfile
    import zlib
    source = "\n".join((ROOT / "tools/dev" / filename).read_text("utf-8-sig") for filename in ("sync.py", "remote.py"))
    command = (r'& $env:LOCALAPPDATA\ScreenAxisDev\python\python.exe -I -B -u -c '
               "'import sys,base64,zlib;exec(zlib.decompress(base64.b64decode(sys.stdin.buffer.readline())))'")
    started = time.monotonic()
    with subprocess.Popen(["ssh", "-T", *OPTIONS, target, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as process:
        process.stdin.write(base64.b64encode(zlib.compress(source.encode())) + b"\n")
        if pages:
            request["pages"] = pages.result()
        process.stdin.write(json.dumps(request).encode() + b"\n")
        process.stdin.flush()
        timings = {}
        for line in process.stdout:
            response = json.loads(line)
            if "send" in response:
                timings["plan"] = round(time.monotonic() - started, 2)
                send = response["send"]
                if send or response["removed"]:
                    stream = io.BytesIO()
                    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                        for name in send:
                            if name not in request["files"]:
                                raise RuntimeError("Unexpected path")
                            archive.write(ROOT / name, name)
                    blob = stream.getvalue()
                    process.stdin.write(str(len(blob)).encode() + b"\n" + blob)
                    process.stdin.flush()
                print(pc, "sent", len(send), "removed", response["removed"], response["components"], flush=True)
            elif "stage" in response:
                timings[response["stage"]] = round(time.monotonic() - started, 2)
            elif "error" in response:
                raise RuntimeError(response["error"])
            elif "result" in response:
                print(pc, response, timings, flush=True)
                return response.get("healthy", True) and process.wait(timeout=5) == 0
            else:
                print(pc, response, flush=True)
        raise RuntimeError("No DEV reply, check SSH host key, PowerShell and setup")


def main(action, target, full):
    import sync
    started = time.monotonic()
    targets = json.loads((LOCAL / "targets.json").read_text("utf-8-sig")) if (LOCAL / "targets.json").exists() else {}
    names = ("PC4", "PC5") if target == "BOTH" else (target,)
    files = sync.inventory(ROOT) if action in ("setup", "status", "deploy") else {}
    pin = sync.checksum(runtime.LOCK.read_bytes())
    package = runtime.package() if action == "setup" else None

    def execute(pc):
        try:
            address = targets.get(pc, "kiosk-" + pc.lower())
            if not address or address.startswith("-") or any(c in address for c in " \t\r\n:"):
                raise RuntimeError("Invalid SSH target")
            if package:
                setup_runtime(pc, address, package, pin)
                if pc == "PC4" and target == "BOTH":
                    allow_client(address, powershell(targets.get("PC5", "kiosk-pc5"), "PC5", "$env:SSH_CONNECTION"))
            return session(pc, address, dict(action=action, pc=pc, files=files, full=full, pin=pin), pages)
        except Exception as error:
            print(pc, "FAILED", type(error).__name__, str(error) if isinstance(error, RuntimeError) else "", flush=True)
            return False
        finally:
            print(pc, f"{time.monotonic() - started:.2f}s", flush=True)

    with ThreadPoolExecutor(3) as pool:
        pages = pool.submit(reference) if action in ("setup", "deploy") else None
        results = list(pool.map(execute, names))
    print("Total", f"{time.monotonic() - started:.2f}s")
    return int(not all(results))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1], sys.argv[2], bool(int(sys.argv[3]))))
