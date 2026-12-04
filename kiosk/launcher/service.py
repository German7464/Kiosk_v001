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
from kiosk.server import create_managed_server, detected_lan_addresses, launch_host


PROBE_HEADER = "X-Kiosk-Launcher-Probe"
WORKER_TOKEN = "KIOSK_LAUNCHER_WORKER_TOKEN"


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


def identify_probe(app, token):
    def application(environ, start_response):
        if environ.get("PATH_INFO") == "/api/version" and environ.get("HTTP_X_KIOSK_LAUNCHER_PROBE") == token:
            def identify(status, headers, exc_info=None):
                return start_response(status, [*headers, (PROBE_HEADER, token)], exc_info)

            return app(environ, identify)
        return app(environ, start_response)
    return application


def worker(host, port):
    token = os.environ.pop(WORKER_TOKEN, None)
    if not token:
        return 2
    if os.name == "nt":
        from kiosk.launcher.windows import inherited_stream

        control = inherited_stream(-10, "rb")
        report = inherited_stream(-11, "w")
    else:
        control = sys.stdin.buffer
        report = sys.stdout
    stage = "bind"
    try:
        with managed_listener(host, int(port)) as listener:
            host, port = listener.getsockname()
            stage = "database"
            app = create_app({"SERVER_HOST": host, "SERVER_PORT": port})
            app.wsgi_app = identify_probe(app.wsgi_app, token)
            stage = "waitress"
            socket_map = {}
            server = create_managed_server(app, listener, socket_map)

            def close_server():
                server.close()
                server.task_dispatcher.shutdown(timeout=4)
                for channel in list(socket_map.values()):
                    channel.close()

            def watch_parent():
                try:
                    control.read(1)
                finally:
                    server.trigger.pull_trigger(close_server)

            threading.Thread(target=watch_parent, daemon=True).start()
            print(json.dumps({"host": host, "port": port}), file=report, flush=True)
            server.run()
            return 0
    except Exception as error:
        print(json.dumps({
            "stage": stage,
            "error": type(error).__name__,
            "code": getattr(error, "winerror", None) or getattr(error, "errno", None),
        }), file=report, flush=True)
        return 1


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
        return f"Не удалось открыть данные Kiosk. Проверьте доступ к папке instance и место на диске. ({report['error']})"
    return f"Не удалось запустить Waitress. Повторите запуск. ({report.get('error', 'нет ответа от сервера')})"


class ServerProcess:
    def __init__(self, notices):
        self.notices = notices
        self.thread = None
        self.stop_requested = threading.Event()

    def start(self, settings):
        if self.thread and self.thread.is_alive():
            return False
        self.stop_requested.clear()
        self.thread = threading.Thread(target=self.supervise, args=(settings,), daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_requested.set()

    def report(self, event, *values):
        self.notices.put((event, *values))

    def supervise(self, settings):
        process = None
        terminal = ("stopped",)
        try:
            host = socket.getaddrinfo(settings.host, settings.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
            if not self.stop_requested.is_set():
                process, token = self.spawn(host, settings.port)
                terminal = self.monitor(process, token, host, settings.port)
        except socket.gaierror:
            terminal = ("server_error", f"Адрес «{settings.host}» не найден. Укажите IPv4-адрес этого компьютера.")
        except Exception as error:
            terminal = ("server_error", f"Не удалось запустить процесс Kiosk. ({type(error).__name__})")
        finally:
            if process is not None:
                try:
                    self.release(process)
                except Exception:
                    self.report("stop_error", "Не удалось проверить завершение процесса Kiosk.")
                    process.wait()
            self.report(*terminal)

    def spawn(self, host, port):
        token = secrets.token_hex(24)
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve().parents[2] / "serve.py"))
        command.extend(["--launcher-worker", host, str(port)])
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, WORKER_TOKEN: token},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return process, token

    def monitor(self, process, token, host, port):
        reports = queue.Queue()

        def read_report():
            try:
                reports.put(json.loads(process.stdout.readline()))
            except (OSError, ValueError):
                reports.put({})

        threading.Thread(target=read_report, daemon=True).start()
        published = False
        bound = None
        deadline = time.monotonic() + 16
        while not self.stop_requested.wait(0.1):
            if not bound:
                try:
                    bound = reports.get_nowait()
                except queue.Empty:
                    pass
                else:
                    if "host" not in bound:
                        return ("server_error", startup_error(bound, host, port))
            if not published and bound and ready(bound["host"], bound["port"], token):
                published = True
                self.report("running", bound["host"], bound["port"])
                if bound["host"] == "0.0.0.0":
                    threading.Thread(target=self.report_lan, args=(bound["port"],), daemon=True).start()
            if process.poll() is not None and (bound or published):
                return ("server_error", f"Сервер завершился. Запустите его снова. (код {process.returncode})")
            if not published and time.monotonic() >= deadline:
                return ("server_error", "Сервер не подтвердил готовность. Повторите запуск и проверьте доступ к данным.")
        return ("stopped",)

    def report_lan(self, port):
        self.report("lan", port, detected_lan_addresses())

    def release(self, process):
        try:
            close_pipe(process.stdin)
            while process.poll() is None:
                try:
                    try:
                        process.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        process.wait(timeout=4)
                except (OSError, subprocess.TimeoutExpired):
                    self.stop_requested.clear()
                    self.report("stop_error", "Не удалось завершить процесс Kiosk. Повторите остановку.")
                    while process.poll() is None and not self.stop_requested.wait(0.2):
                        pass
        finally:
            close_pipe(process.stdout)
