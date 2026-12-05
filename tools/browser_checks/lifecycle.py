import _winapi
import argparse
import json
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from kiosk.launcher.windows import chromium_windows

from .__main__ import ROOT, local_json
from .windows import listening_ports


SYNCHRONIZE = 0x00100000
TERMINATE = 0x0001
FAKE_PATH = "/devtools/browser/01234567-aaaa-bbbb-cccc-0123456789ab"


def wait(description, condition, timeout=40):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = condition()
        if result is not None:
            return result
        time.sleep(0.08)
    raise AssertionError(f"Timed out waiting for {description}.")


class Run:
    def __init__(self, base, label, *args):
        self.base = base / label
        self.base.mkdir()
        with (self.base / "runner.log").open("wb") as stream:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "tools.browser_checks", "--scenario", "smoke", "--runs-dir", str(self.base),
                 "--startup-timeout", "18", *args],
                cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
            )

    def manifest(self):
        for path in self.base.glob("*/run.json"):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except PermissionError:
                return None
        return None

    def phase(self, target):
        def read():
            state = self.manifest()
            if state is not None and state["phase"] == target:
                return state
            if self.process.poll() is not None:
                raise AssertionError((self.base.name, (self.base / "runner.log").read_text(encoding="utf-8")))
            return None
        return wait(self.base.name + " " + target, read)

    def signal_file(self, name):
        manifest = self.manifest()
        assert manifest is not None, self.base
        (Path(manifest["profile"]).parent / name).touch()

    def audit(self, code, outcome, forced=None):
        assert self.process.wait(timeout=45) == code, (self.base.name, self.manifest())
        state = self.manifest()
        assert state["outcome"] == outcome, state
        assert state["remaining_pids"] == state["remaining_ports"] == [], state
        assert not set(state["ports"]) & listening_ports().keys(), state
        if forced is not None:
            assert state["forced"] == forced, state
        if outcome == "passed":
            assert state["browser_close_requested"], state
        print(f"{self.base.name}: {outcome}, zero processes and ports", flush=True)
        return state


class OldEndpoint(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests += 1
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.server.server_port}{FAKE_PATH}",
            "run_id": "old-run", "pid": 0,
        }).encode())

    def log_message(self, *_):
        pass


def occupying(stack, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), OldEndpoint)
    server.requests = 0
    stack.callback(server.server_close)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stack.callback(server.shutdown)
    return server


def wait_for_handles(handles, ports):
    def clean():
        exited = all(_winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_OBJECT_0 for handle in handles)
        return True if exited and not set(ports) & listening_ports().keys() else None
    wait("processes and ports after forced runner termination", clean, 15)


def forced_runner(run):
    started = run.phase("testing")
    with ExitStack() as stack:
        handles = []
        for pid in started["pids"]:
            try:
                handle = _winapi.OpenProcess(SYNCHRONIZE, False, pid)
            except OSError as error:
                if error.winerror != 87:
                    raise
                continue
            stack.callback(_winapi.CloseHandle, handle)
            handles.append(handle)
        assert len(handles) >= 3, started
        runner = _winapi.OpenProcess(TERMINATE | SYNCHRONIZE, False, started["runner_pid"])
        stack.callback(_winapi.CloseHandle, runner)
        assert _winapi.WaitForSingleObject(runner, 0) != _winapi.WAIT_OBJECT_0, started
        _winapi.TerminateProcess(runner, 91)
        assert _winapi.WaitForSingleObject(runner, 5000) == _winapi.WAIT_OBJECT_0
        wait_for_handles(handles, (started["browser_port"], started["server_port"]))
        run.process.wait(timeout=8)
        return {"pid_count_before_kill": len(handles), "remaining_pids": [], "remaining_ports": []}


def main():
    parser = argparse.ArgumentParser(description="Exercise Windows Chrome job cleanup and endpoint ownership.")
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "build" / "browser-checks")
    args = parser.parse_args()
    base = args.runs_dir / f"lifecycle-{uuid4().hex}"
    base.mkdir(parents=True)
    print(f"Lifecycle report: {base}", flush=True)
    report = {}
    started = []

    def launch(label, *flags):
        run = Run(base, label, *flags)
        started.append(run)
        return run

    try:
        visible = launch("visible-control", "--visible", "--case-arg=hold", "--timeout", "600", "--close-timeout", "2")
        control = visible.phase("testing")
        control_port = control["browser_port"]
        control_pid = next(iter(listening_ports()[control_port]))
        control_endpoint = local_json(control_port, "/json/version")["webSocketDebuggerUrl"]
        window = wait("independent visible Chrome window",
                      lambda: next((hwnd for hwnd, pid in chromium_windows() if pid == control_pid), None))

        sequential = [launch(f"normal-{index:02}").audit(0, "passed", False) for index in range(1, 11)]
        report["sequential"] = len(sequential)
        concurrent = [launch("parallel-a"), launch("parallel-b")]
        receipts = [run.audit(0, "passed", False) for run in concurrent]
        assert not set(receipts[0]["ports"]) & set(receipts[1]["ports"]), receipts
        assert len({state["profile"] for state in [*sequential, *receipts]}) == 12
        report["concurrent"] = len(receipts)
        report["test_error"] = launch("test-error", "--case-arg=fail").audit(1, "failed", False)["outcome"]
        report["timeout"] = launch("timeout", "--case-arg=hold", "--timeout", "1.5",
                                   "--close-timeout", "2").audit(124, "timed_out", True)["outcome"]
        cancelled = launch("cancelled", "--case-arg=hold", "--close-timeout", "2")
        cancelled.phase("testing")
        cancelled.signal_file("cancel")
        report["cancelled"] = cancelled.audit(130, "cancelled", True)["outcome"]
        report["runner_killed"] = forced_runner(launch("runner-killed", "--case-arg=hold"))
        print("runner-killed: zero processes and ports after hard termination", flush=True)

        with ExitStack() as stack:
            old_browser, old_server = occupying(stack, 0), occupying(stack, 0)
            used = launch("occupied-ports").audit(0, "passed", False)
            assert not set(used["ports"]) & {old_browser.server_port, old_server.server_port}
            wrong = launch("foreign-devtools", "--chrome", sys.executable)
            state = wrong.phase("starting_chrome")
            (Path(state["profile"]) / "DevToolsActivePort").write_text(f"{old_browser.server_port}\n{FAKE_PATH}\n", encoding="ascii")
            rejected = wrong.audit(1, "failed", False)
            assert "owned by a different process" in rejected["message"], rejected
            assert old_browser.requests == old_server.requests == 0
            report["occupied_ports"] = [old_browser.server_port, old_server.server_port]
            report["foreign_listener_rejected"] = True

        assert local_json(control_port, "/json/version")["webSocketDebuggerUrl"] == control_endpoint
        assert (window, control_pid) in chromium_windows()
        report["visible_control_survived"] = True
        print("The separate visible Chrome remained open with the same window and endpoint.", flush=True)
        visible.signal_file("cancel")
        visible.audit(130, "cancelled", True)
    finally:
        for run in started:
            if run.process.poll() is None:
                if run.manifest() is not None:
                    run.signal_file("cancel")
                try:
                    run.process.wait(timeout=23)
                except subprocess.TimeoutExpired:
                    if run.manifest() is not None:
                        pid = run.manifest()["runner_pid"]
                        handle = _winapi.OpenProcess(TERMINATE, False, pid)
                        try:
                            _winapi.TerminateProcess(handle, 92)
                        finally:
                            _winapi.CloseHandle(handle)
        (base / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
