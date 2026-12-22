import io
import sys

from werkzeug.wrappers import Response

from kiosk.features.devices.management import approved_management
from kiosk.updates.storage import HEX, canonical, valid_id

from .protocol import MAX_REQUEST, TLS_NAME, check, document


MANAGEMENT_UPLOAD = 20 * 1024**2 + MAX_REQUEST
MANAGEMENT_DOWNLOAD = 32 * 1024**2 + MAX_REQUEST
REQUEST_HEADERS = {"Content-Type", "Accept", "Range", "X-CSRF-Token", "Cookie"}
RESPONSE_HEADERS = {
    "Content-Type", "Content-Range", "Accept-Ranges", "Location", "Set-Cookie", "Retry-After",
    "X-Kiosk-Update", "X-Frame-Options", "Content-Security-Policy", "Content-Disposition",
}


def pack(metadata, payload):
    head = canonical(metadata)
    check(len(head) <= MAX_REQUEST, "metadata_too_large", 413)
    return head + b"\n" + payload


def unpack(data, *, incoming=False):
    end = data.find(b"\n", 0, MAX_REQUEST + 1)
    check(0 < end <= MAX_REQUEST, "invalid_envelope", 400)
    return document(data[:end], 400 if incoming else 0), data[end + 1:]


def safe_headers(headers, allowed):
    return isinstance(headers, dict) and headers.keys() <= allowed and all(
        isinstance(value, str) and value.isascii() and all(32 <= ord(char) < 127 for char in value)
        for value in headers.values()
    )


def permitted_path(path):
    return (isinstance(path, str) and len(path) <= 2048 and (
        path in ("/admin", "/preview", "/kiosk", "/kiosk/feed", "/tv")
        or path.startswith(("/admin/", "/static/", "/web/", "/api/"))
    ) and not any(char in path for char in ("?", "#", "\\", "\0", "\n", "\r"))
        and not any(part in (".", "..") for part in path.split("/")))


def dispatch(app, database, device, source, data, *, enrollment=None):
    check(approved_management(database, device), "management_denied", 403)
    metadata, payload = unpack(data, incoming=True)
    check(metadata.keys() == {"session", "method", "path", "query", "headers"}, "invalid_request", 400)
    method, path, query = metadata["method"], metadata["path"], metadata["query"]
    headers = metadata["headers"]
    check(valid_id(metadata["session"], HEX) and permitted_path(path)
          and isinstance(query, str) and query.isascii() and all(32 <= ord(char) < 127 for char in query)
          and safe_headers(headers, REQUEST_HEADERS) and (method == "POST" or method in ("GET", "HEAD") and not payload),
          "invalid_request", 400)
    check(len(payload) <= app.config["MAX_CONTENT_LENGTH"], "request_too_large", 413)
    environ = {
        "wsgi.version": (1, 0), "wsgi.url_scheme": "https", "wsgi.multithread": True,
        "wsgi.multiprocess": False, "wsgi.run_once": False, "wsgi.errors": sys.stderr,
        "wsgi.input": io.BytesIO(payload), "CONTENT_LENGTH": str(len(payload)),
        "REQUEST_METHOD": method, "SCRIPT_NAME": "", "PATH_INFO": path.encode("utf-8").decode("latin-1"),
        "QUERY_STRING": query, "REMOTE_ADDR": source, "SERVER_NAME": TLS_NAME, "SERVER_PORT": "443",
        "SERVER_PROTOCOL": "HTTP/1.1", "HTTP_HOST": TLS_NAME,
        "screen_axis.management_device": device, "screen_axis.management_session": metadata["session"],
        "screen_axis.enrollment": enrollment,
    }
    for name, value in headers.items():
        key = "CONTENT_TYPE" if name == "Content-Type" else "HTTP_" + name.upper().replace("-", "_")
        environ[key] = value
    with Response.from_app(app, environ) as response:
        selected = {name: response.headers[name] for name in RESPONSE_HEADERS if name in response.headers}
        check(safe_headers(selected, RESPONSE_HEADERS), "invalid_response", 502)
        output = io.BytesIO()
        for chunk in response.iter_encoded():
            check(output.tell() + len(chunk) <= MANAGEMENT_DOWNLOAD - MAX_REQUEST, "response_too_large", 502)
            output.write(chunk)
        return pack({"status": response.status_code, "headers": selected}, output.getvalue())
