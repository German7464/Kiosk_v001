import http.client
import json
import os
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from kiosk.app import create_app
from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.native_display import chrome_profile
from kiosk.core.diagnostics import DiagnosticJournal, error_code, error_reason
from kiosk.server import create_managed_server, detected_lan_addresses, launch_host
from kiosk.updates.maintenance import DRAIN_SECONDS, Maintenance
from kiosk.updates.storage import ROOT_ENV, SLOT_ENV, TRIAL_ENV, Installation


PROBE_HEADER = "X-Kiosk-Launcher-Probe"
WORKER_TOKEN = "KIOSK_LAUNCHER_WORKER_TOKEN"
WORKER_OPERATION = "KIOSK_LAUNCHER_OPERATION"
LOG_UNAVAILABLE = "KIOSK_LOG_UNAVAILABLE"


def close_pipe(stream):
    try:
        stream.close()
    except (OSError, ValueError):
        return False
    return True


def managed_listener(host, port):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, port))
        return listener
    except BaseException:
        listener.close()
        raise


def identify_probe(app, token, on_ready=lambda: None):
    seen = False

    def application(environ, start_response):
        if environ.get("PATH_INFO") == "/api/version" and environ.get("HTTP_X_KIOSK_LAUNCHER_PROBE") == token:
            def identify(status, headers, exc_info=None):
                nonlocal seen
                if not seen and status.startswith("200 "):
                    seen = True
                    on_ready()
                return start_response(status, [*headers, (PROBE_HEADER, token)], exc_info)

            return app(environ, identify)
        return app(environ, start_response)
    return application


def worker(host, port):
    token = os.environ.pop(WORKER_TOKEN, None)
    operation = os.environ.pop(WORKER_OPERATION, None)
    if not token:
        return 2
    if os.name == "nt":
        from kiosk.launcher.windows import inherited_stream

        control = inherited_stream(-10, "rb")
        report = inherited_stream(-11, "w")
        warnings = inherited_stream(-12, "w")
    else:
        control = sys.stdin.buffer
        report = sys.stdout
        warnings = sys.stderr

    def report_unavailable():
        try:
            print(LOG_UNAVAILABLE, file=warnings, flush=True)
        except (OSError, ValueError):
            pass

    trial = os.environ.get(TRIAL_ENV) == "probe"
    if trial and (host != "127.0.0.1" or int(port) != 0):
        return 2
    journal_dir = Config.BASE_DIR.parent / "probe-logs" if trial else Config.INSTANCE_DIR / "logs"
    journal = DiagnosticJournal(journal_dir, "server", report_unavailable)
    journal.record("worker_started", operation=operation)
    stage = "bind"
    try:
        with managed_listener(host, int(port)) as listener:
            host, port = listener.getsockname()
            stage = "database"
            app = create_app({"SERVER_HOST": host, "SERVER_PORT": port}, diagnostics=None if trial else journal)
            if os.name == "nt" and not trial:
                from kiosk.launcher.browser import close_chrome_display

                app.extensions["close_chrome_display"] = lambda: close_chrome_display(chrome_profile(Config.INSTANCE_DIR, port))
            app.wsgi_app = identify_probe(app.wsgi_app, token, lambda: journal.record("server_ready", operation=operation))
            if trial:
                probe_wsgi = app.wsgi_app

                def trial_application(environ, start_response):
                    if environ.get("REQUEST_METHOD") not in ("GET", "HEAD") or environ.get("HTTP_X_KIOSK_LAUNCHER_PROBE") != token:
                        start_response("403 Forbidden", [("Content-Length", "0")])
                        return [b""]
                    return probe_wsgi(environ, start_response)

                app.wsgi_app = trial_application
            stage = "waitress"
            socket_map = {}
            installation = Installation(os.environ[ROOT_ENV]) if not trial and ROOT_ENV in os.environ else None
            maintenance = Maintenance(installation, os.environ.get(SLOT_ENV))
            app.extensions["maintenance"] = maintenance
            app.wsgi_app = maintenance.wrap(app.wsgi_app)
            stopped = threading.Event()
            server = create_managed_server(app, listener, socket_map)

            def close_server():
                journal.record("server_stop_requested", operation=operation)
                server.close()
                server.task_dispatcher.shutdown(timeout=4)
                for channel in list(socket_map.values()):
                    channel.close()

            def watch_parent():
                try:
                    while command := control.read(1):
                        if command not in (b"D", b"U") or maintenance.stop_after_writes(DRAIN_SECONDS):
                            break
                        print(json.dumps({"stop_timeout": True}), file=report, flush=True)
                finally:
                    server.trigger.pull_trigger(close_server)

            if installation:
                threading.Thread(target=maintenance.watch, args=(stopped,), daemon=True).start()
            print(json.dumps({"host": host, "port": port}), file=report, flush=True)
            threading.Thread(target=watch_parent, daemon=True).start()
            try:
                server.run()
            finally:
                stopped.set()
            journal.record("server_stopped", operation=operation)
            return 0
    except Exception as error:
        code = error_code(error)
        if stage == "database":
            journal.record("database_failed", error_reason(error), code, operation=operation, error=error)
        else:
            reason = "port_unavailable" if stage == "bind" and code in {98, 10013, 10048} else stage
            journal.record("server_start_failed", reason, code, operation=operation, error=error)
        print(json.dumps({
            "stage": stage,
            "error": type(error).__name__,
            "code": getattr(error, "winerror", None) or getattr(error, "errno", None),
        }), file=report, flush=True)
        return 1
    finally:
        journal.close()


def ready(host, port, token):
    connection = http.client.HTTPConnection(launch_host(host), port, timeout=0.6)
    try:
        connection.request("GET", "/api/version", headers={PROBE_HEADER: token})
        response = connection.getresponse()
        return response.status == 200 and response.getheader(PROBE_HEADER) == token
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def startup_error(report, host, port):
    if report.get("stage") == "bind":
        code = report["code"]
        if code in {98, 10013, 10048}:
            return f"Порт {port} занят или зарезервирован Windows. Выберите другой порт в настройках. (код {code})"
        return f"Не удалось привязаться к {host}:{port}. Проверьте адрес этого компьютера. (код {code or report['error']})"
    if report.get("stage") == "database":
        return f"Не удалось открыть данные {PRODUCT_NAME}. Проверьте доступ к папке instance и место на диске. ({report['error']})"
    return f"Не удалось запустить Waitress. Повторите запуск. ({report.get('error', 'нет ответа от сервера')})"


class ServerProcess:
    def __init__(self, notices, journal=None):
        self.notices = notices
        self.journal = journal
        self.thread = None
        self.stop_requested = threading.Event()
        self.draining = threading.Event()
        self.force_requested = threading.Event()
        self.operation = None

    def start(self, settings):
        if self.thread and self.thread.is_alive():
            return False
        self.stop_requested.clear()
        self.draining.clear()
        self.force_requested.clear()
        self.operation = secrets.token_hex(16)
        self.log("server_start_requested")
        self.thread = threading.Thread(target=self.supervise, args=(settings,), daemon=True)
        self.thread.start()
        return True

    def stop(self, drain=False):
        if drain:
            self.draining.set()
        self.stop_requested.set()
        self.log("server_stop_requested")

    def force_stop(self):
        self.force_requested.set()
        self.log("server_stop_requested")

    def log(self, event, reason="normal", code=None, error=None):
        if self.journal is not None:
            self.journal.record(event, reason, code, operation=self.operation, error=error)

    def report(self, event, *values):
        self.notices.put((event, *values))

    def supervise(self, settings):
        process = None
        terminal = ("stopped",)
        try:
            host = socket.getaddrinfo(settings.host, settings.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
            if not self.stop_requested.is_set() and not self.force_requested.is_set():
                process, token = self.spawn(host, settings.port)
                terminal = self.monitor(process, token, host, settings.port)
        except socket.gaierror as error:
            self.log("server_start_failed", "address_resolution", error_code(error), error)
            terminal = ("server_error", f"Адрес «{settings.host}» не найден. Укажите IPv4-адрес этого компьютера.")
        except Exception as error:
            self.log("server_start_failed", "spawn", error_code(error), error)
            terminal = ("server_error", f"Не удалось запустить процесс {PRODUCT_NAME}. ({type(error).__name__})")
        finally:
            if process is not None:
                try:
                    self.release(process)
                except Exception as error:
                    self.log("server_stop_failed", error_reason(error), error_code(error), error)
                    self.report("stop_error", f"Не удалось проверить завершение процесса {PRODUCT_NAME}.")
                    process.wait()
            if terminal[0] == "stopped":
                self.log("server_stopped")
            self.report(*terminal)

    def spawn(self, host, port):
        token = secrets.token_hex(24)
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve().parents[2] / "serve.py"))
        command.extend(["--launcher-worker", host, str(port)])
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, WORKER_TOKEN: token, WORKER_OPERATION: self.operation},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return process, token

    def monitor(self, process, token, host, port):
        reports = queue.Queue()

        def read_report():
            try:
                for line in process.stdout:
                    reply = json.loads(line)
                    if not isinstance(reply, dict):
                        break
                    reports.put(reply)
            except (OSError, ValueError):
                pass

        def read_diagnostic_signal():
            try:
                for line in process.stderr:
                    if line.strip() == LOG_UNAVAILABLE.encode("ascii"):
                        self.report("journal_unavailable")
            except (OSError, ValueError):
                pass

        threading.Thread(target=read_report, daemon=True).start()
        threading.Thread(target=read_diagnostic_signal, daemon=True).start()
        published = False
        bound = None
        stop_sent = False
        next_lan = 0
        last_lan = None
        deadline = time.monotonic() + 16
        while True:
            if self.force_requested.is_set() and not self.draining.is_set():
                process.terminate()
                process.wait(timeout=6)
                return ("stopped",)
            if self.stop_requested.is_set() and not stop_sent and process.poll() is None:
                try:
                    process.stdin.write(b"U" if self.draining.is_set() else b"D")
                    process.stdin.flush()
                except (OSError, ValueError):
                    if process.poll() is None:
                        raise
                stop_sent = True
            try:
                reply = reports.get(timeout=0.1)
            except queue.Empty:
                reply = {}
            if reply.get("stop_timeout"):
                stop_sent = False
                self.stop_requested.clear()
                self.draining.clear()
                self.report("stop_timeout", "Сохранение ещё выполняется. Сервер продолжает работу.")
            elif "host" in reply:
                bound = reply
            elif reply:
                reason, code = reply.get("stage", "protocol"), reply.get("code")
                if reason == "bind" and code in {98, 10013, 10048}:
                    reason = "port_unavailable"
                self.log("server_start_failed", reason, code)
                return ("server_error", startup_error(reply, host, port))
            if not published and not stop_sent and bound and ready(bound["host"], bound["port"], token):
                published = True
                self.log("server_ready")
                self.report("running", bound["host"], bound["port"])
            now = time.monotonic()
            if published and bound["host"] == "0.0.0.0" and now >= next_lan:
                next_lan = now + 10
                addresses = detected_lan_addresses()
                if last_lan != addresses:
                    last_lan = addresses
                    self.report("lan", bound["port"], addresses)
            if process.poll() is not None and (bound or published or stop_sent):
                if stop_sent and not process.returncode:
                    return ("stopped",)
                self.log("server_exited", "unexpected", process.returncode)
                return ("server_error", f"Сервер завершился. Запустите его снова. (код {process.returncode})")
            if not published and not stop_sent and now >= deadline:
                self.log("server_start_failed", "readiness_timeout")
                return ("server_error", "Сервер не подтвердил готовность. Повторите запуск и проверьте доступ к данным.")

    def release(self, process):
        try:
            if not close_pipe(process.stdin):
                self.log("pipe_failed", "close")
            while process.poll() is None:
                try:
                    try:
                        process.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        process.wait(timeout=4)
                except (OSError, subprocess.TimeoutExpired) as error:
                    self.log("server_stop_failed", error_reason(error), error_code(error), error)
                    self.stop_requested.clear()
                    self.report("stop_error", f"Не удалось завершить процесс {PRODUCT_NAME}. Повторите остановку.")
                    while process.poll() is None and not self.stop_requested.wait(0.2):
                        pass
        finally:
            if not close_pipe(process.stdout):
                self.log("pipe_failed", "close")
            if not close_pipe(process.stderr):
                self.log("pipe_failed", "close")
