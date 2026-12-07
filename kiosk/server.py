import hmac
import http.client
import logging
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from waitress import create_server
from waitress.channel import HTTPChannel
from waitress.parser import HTTPRequestParser
from waitress.server import BaseWSGIServer
from waitress.task import ErrorTask
from waitress.utilities import RequestEntityTooLarge

from kiosk.app import create_app
from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.credentials import admin_password_command
from kiosk.core.diagnostics import DiagnosticJournal, error_code, error_reason
from kiosk.core.security import LOCAL_CHALLENGE, LOCAL_PROOF, load_session_key, local_server_proof


def kiosk_url(host, port):
    display_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    return f"http://{display_host}:{port}/kiosk"


def base_url(host, port):
    display_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    return f"http://{display_host}:{port}"


def runtime_base_directory():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parent.parent


def active_urls(host, port):
    root = base_url(host, port)
    return [
        f"{root}/kiosk",
        f"{root}/kiosk/feed",
        f"{root}/tv",
        f"{root}/preview",
        f"{root}/admin/login",
        f"{root}/api/version",
    ]


def display_url(port, path, host="127.0.0.1"):
    display_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    return f"http://{display_host}:{port}{path}"


def launch_host(host):
    return "127.0.0.1" if host in {"0.0.0.0", ""} else host


def clientkiosk_search_directories(base_dir=None):
    return [Path(base_dir or runtime_base_directory()).resolve()]


def find_clientkiosk_executable(base_dir=None):
    for directory in clientkiosk_search_directories(base_dir):
        candidate = directory / "ClientKiosk.exe"
        if candidate.is_file() and candidate.resolve() == candidate:
            return candidate

    return None


def detected_lan_addresses():
    if os.name == "nt":
        from kiosk.launcher.windows import local_ipv4_addresses

        try:
            return local_ipv4_addresses()
        except OSError:
            return []
    addresses = []

    try:
        hostnames = {socket.gethostname(), socket.getfqdn()}
    except OSError:
        hostnames = set()

    for hostname in hostnames:
        if not hostname:
            continue

        try:
            infos = socket.getaddrinfo(hostname, None, family=socket.AF_INET)
        except OSError:
            infos = []

        for info in infos:
            address = info[4][0]
            if address.startswith("127.") or address in addresses:
                continue
            addresses.append(address)

    try:
        _, _, hostname_addresses = socket.gethostbyname_ex(socket.gethostname())
    except OSError:
        hostname_addresses = []

    for address in hostname_addresses:
        if address.startswith("127.") or address in addresses:
            continue
        addresses.append(address)

    return sorted(addresses)


def connection_urls(host, port):
    urls = []

    if host in {"0.0.0.0", ""}:
        addresses = detected_lan_addresses()
    elif host.startswith("127.") or host == "localhost":
        addresses = []
    else:
        addresses = [host]

    if not addresses:
        return urls

    for address in addresses:
        urls.extend(active_urls(address, port))

    return urls


def lan_urls(host, port):
    return connection_urls(host, port)


def local_server_is_ready(host, port):
    if not (Config.INSTANCE_DIR / "session.key").is_file():
        return False
    challenge = secrets.token_hex(24)
    key = load_session_key(Config.INSTANCE_DIR)
    expected = local_server_proof(key, port, challenge)
    connection = http.client.HTTPConnection(launch_host(host), port, timeout=0.7)
    try:
        connection.request("GET", "/api/version", headers={LOCAL_CHALLENGE: challenge})
        response = connection.getresponse()
        proof = response.getheader(LOCAL_PROOF, "")
        return response.status == 200 and proof.isascii() and hmac.compare_digest(proof, expected)
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()


def browser_candidates():
    if os.name != "nt":
        return [path for browser in ("msedge", "chrome", "google-chrome") if (path := shutil.which(browser))]
    program_files = os.environ.get("PROGRAMFILES", "")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", "")
    local_appdata = os.environ.get("LOCALAPPDATA", "")

    candidates = [
            Path(program_files) / "Microsoft/Edge/Application/msedge.exe" if program_files else None,
            Path(program_files_x86) / "Microsoft/Edge/Application/msedge.exe" if program_files_x86 else None,
            Path(program_files) / "Google/Chrome/Application/chrome.exe" if program_files else None,
            Path(program_files_x86) / "Google/Chrome/Application/chrome.exe" if program_files_x86 else None,
            Path(local_appdata) / "Google/Chrome/Application/chrome.exe" if local_appdata else None,
    ]

    return [str(candidate) for candidate in candidates
            if candidate and candidate.is_absolute() and candidate.is_file() and candidate.resolve() == candidate]


def launch_browser(url, kiosk_mode=False):
    browser_path = None
    browser_arguments = []

    for candidate in browser_candidates():
        browser_name = Path(candidate).name.lower()
        if "msedge" in browser_name:
            browser_path = candidate
            browser_arguments = ["--new-window", url]
            if kiosk_mode:
                browser_arguments = ["--kiosk", "--edge-kiosk-type=fullscreen", "--no-first-run", "--new-window", url]
            break
        if "chrome" in browser_name:
            browser_path = candidate
            browser_arguments = ["--new-window", url]
            if kiosk_mode:
                browser_arguments = ["--start-fullscreen", "--new-window", url]
            break

    if browser_path is not None:
        try:
            subprocess.Popen([browser_path, *browser_arguments], close_fds=False)
            return True
        except OSError:
            pass

    try:
        if webbrowser.open(url, new=1):
            return True
    except webbrowser.Error:
        pass

    return False


def server_information_lines(host, port):
    lines = [
        f"Bound server: http://{host}:{port}",
        f"Local URLs ({launch_host(host)}):",
        *active_urls(launch_host(host), port),
        "Manual stop: Ctrl+C",
    ]

    extra_urls = lan_urls(host, port)
    if extra_urls:
        lines.append("LAN URLs:")
        lines.extend(extra_urls)

    if host == "127.0.0.1":
        lines.append("Other devices cannot connect to 127.0.0.1.")
    elif host in {"0.0.0.0", ""}:
        lines.append("Other devices should use the computer LAN IP address.")
    else:
        lines.append(f"Other devices should use http://{host}:{port}.")

    lines.append(
        f"If another device cannot connect, disable VPN, check that both devices are on the same Wi-Fi, and allow TCP port {port} in Windows Firewall."
    )

    return lines


def startup_message(app):
    host = app.config["SERVER_HOST"]
    port = app.config["SERVER_PORT"]
    lines = [f"Starting {PRODUCT_NAME} with Waitress", *server_information_lines(host, port)]
    return "\n".join(lines)


def launch_clientkiosk(client_path, host, port, path):
    client_host = launch_host(host)
    client_mode = "tv" if path == "/tv" else "kiosk"
    command = [
        str(client_path),
        "--url",
        display_url(port, path, client_host),
        "--host",
        client_host,
        "--port",
        str(port),
        "--mode",
        client_mode,
    ]

    try:
        subprocess.Popen(command, close_fds=False, cwd=str(client_path.parent))
        return True
    except OSError:
        return False


def startup_launch_lines(host, port, path="/kiosk", auto_launch=True, base_dir=None):
    url = display_url(port, path, launch_host(host))
    lines = [
        f"Automatic kiosk client/browser launch: {'enabled' if auto_launch else 'disabled'}",
    ]

    if not auto_launch:
        lines.append("Automatic client/browser launch disabled with --no-client.")
        lines.append(f"Open this URL manually: {url}")
        return lines

    client_path = find_clientkiosk_executable(base_dir)

    if client_path is not None:
        lines.append(f"ClientKiosk.exe found: {client_path}")
        if launch_clientkiosk(client_path, host, port, path):
            lines.append(f"ClientKiosk.exe launched: {client_path}")
            return lines
        lines.append("ClientKiosk.exe failed to launch.")
    else:
        lines.append("ClientKiosk.exe was not found.")

    if launch_browser(url, kiosk_mode=True):
        lines.append("Default browser fallback launched.")
        return lines

    lines.append("Default browser could not be opened.")
    lines.append(f"Open this URL manually: {url}")
    return lines


def reset_admin_password_command(app=None):
    return admin_password_command(lambda: app if app is not None else create_app())


def setup_admin_command(app=None):
    return admin_password_command(lambda: app if app is not None else create_app(), setup=True)


class UploadRequestParser(HTTPRequestParser):
    def received(self, data):
        consumed = super().received(data)
        if isinstance(self.error, RequestEntityTooLarge):
            return len(data)
        return consumed


class UploadErrorTask(ErrorTask):
    def execute(self):
        super().execute()
        self.channel.rejected_upload = isinstance(self.request.error, RequestEntityTooLarge)


class KioskHTTPChannel(HTTPChannel):
    parser_class = UploadRequestParser
    error_task_class = UploadErrorTask
    rejected_upload = False
    drain_deadline = None

    def send_continue(self):
        if self.request.error is None:
            super().send_continue()

    def readable(self):
        if self.drain_deadline is not None:
            return monotonic() < self.drain_deadline
        return super().readable()

    def writable(self):
        if self.drain_deadline is not None:
            return monotonic() >= self.drain_deadline
        return super().writable()

    def handle_read(self):
        if self.drain_deadline is None:
            return super().handle_read()
        try:
            data = self.socket.recv(min(self.adj.recv_bytes, self.drain_remaining))
        except BlockingIOError:
            return
        except OSError:
            data = b""
        self.drain_remaining -= len(data)
        if not data or not self.drain_remaining:
            super().handle_close()

    def handle_close(self):
        if self.rejected_upload and self.drain_deadline is None and not self.total_outbufs_len:
            try:
                self.socket.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            else:
                self.drain_deadline = monotonic() + 1
                self.drain_remaining = self.adj.max_request_body_size + self.adj.recv_bytes
                return
        super().handle_close()


def create_kiosk_server(app, socket_map, **options):
    server = create_server(
        app,
        map=socket_map,
        max_request_body_size=app.config["MAX_CONTENT_LENGTH"],
        expose_tracebacks=False,
        asyncore_loop_timeout=0.25,
        **options,
    )
    for listener in socket_map.values():
        if isinstance(listener, BaseWSGIServer):
            listener.channel_class = KioskHTTPChannel
    return server


def create_managed_server(app, listener, socket_map):
    return create_kiosk_server(app, socket_map, sockets=[listener])


@contextmanager
def serving_application(overrides):
    operation = secrets.token_hex(16)
    journal = DiagnosticJournal(Config.INSTANCE_DIR / "logs", "server")
    journal.record("worker_started", operation=operation)
    try:
        try:
            app = create_app(overrides, diagnostics=journal)
        except Exception as error:
            journal.record("database_failed", error_reason(error), error_code(error), operation=operation, error=error)
            raise
        yield app, journal, operation
    finally:
        journal.close()


def serve_with_diagnostics(app, journal, operation):
    try:
        logging.basicConfig()
        server = create_kiosk_server(
            app, {}, host=app.config["SERVER_HOST"], port=app.config["SERVER_PORT"],
        )
        server.print_listen("Serving on http://{}:{}")
        server.run()
    except Exception as error:
        code = error_code(error)
        reason = "port_unavailable" if code in {98, 10013, 10048} else "waitress"
        journal.record("server_start_failed", reason, code, operation=operation, error=error)
        raise
    journal.record("server_stopped", operation=operation)


def run_waitress(host=None, port=None):
    overrides = {}

    if host is not None:
        overrides["SERVER_HOST"] = host

    if port is not None:
        overrides["SERVER_PORT"] = port

    with serving_application(overrides) as (app, journal, operation):
        print(startup_message(app), flush=True)
        serve_with_diagnostics(app, journal, operation)


def run_waitress_with_launcher(host=None, port=None, path="/kiosk", auto_launch=True):
    from kiosk.launcher.service import ServerProcess
    from kiosk.launcher.settings import Settings

    def announce(bound_host, bound_port):
        for line in (*server_information_lines(bound_host, bound_port),
                     *startup_launch_lines(bound_host, bound_port, path=path, auto_launch=auto_launch)):
            print(line, flush=True)

    try:
        settings = Settings(host=host or Config.SERVER_HOST, port=port if port is not None else Config.SERVER_PORT)
        if local_server_is_ready(settings.host, settings.port):
            print(f"This {PRODUCT_NAME} installation is already serving.", flush=True)
            announce(settings.host, settings.port)
            return 0
    except (ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1

    notices = queue.Queue()
    server = ServerProcess(notices)
    server.start(settings)
    try:
        while True:
            event, *values = notices.get()
            if event == "running":
                announce(*values)
            elif event == "server_error":
                print(values[0], file=sys.stderr)
                return 1
            elif event == "stopped":
                return 0
    except KeyboardInterrupt:
        server.stop()
        try:
            while server.thread.is_alive():
                try:
                    event, *values = notices.get(timeout=0.25)
                except queue.Empty:
                    continue
                if event == "stop_timeout":
                    print(f"{values[0]} Press Ctrl+C again to force Stop.", file=sys.stderr, flush=True)
        except KeyboardInterrupt:
            server.force_stop()
            server.thread.join(8)
        return 0
