import json
import socket
from http.client import HTTPConnection
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from kiosk.features.api.pages import STYLE
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.player import OfflinePlayer
from tests import test_display_cache as fixtures


class OfflinePlayerTests(fixtures.DisplayCacheFixture):
    def launch(self, mode="tv", language="ru"):
        self.binding["screen"] = mode
        self.cache = self.open()
        self.cache.apply(self.manifest(1), self.fetch)
        self.snapshot = self.open().current()
        self.player = OfflinePlayer(self.snapshot, screen=mode, language=language)
        self.addCleanup(self.player.stop)
        url = urlsplit(self.player.start())
        self.address = url.hostname, url.port
        self.origin = f"http://{url.netloc}"
        self.cookie = ""
        return url.path

    def request(self, path, status=200, *, method="GET", stream=False, **headers):
        client = HTTPConnection(*self.address, timeout=5)
        self.addCleanup(client.close)
        client.request(method, path, headers={"Cookie": self.cookie, **headers})
        response = client.getresponse()
        self.addCleanup(response.close)
        self.assertEqual(response.status, status)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        if stream:
            return response
        body = response.read()
        if status == 303:
            self.assertEqual(response.getheader("Location"), "/" + self.binding["screen"])
            cookie = response.getheader("Set-Cookie")
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Strict", cookie)
            self.cookie = cookie.split(";")[0]
        client.close()
        return body

    def test_scoped_one_time_entry_and_deadline(self):
        expired = self.launch()
        self.request("/tv", 403)
        with patch("kiosk.windows_client.player.time.monotonic", return_value=self.player._expires):
            self.request(expired, 403)
        old = urlsplit(self.player.entry_url()).path
        entry = urlsplit(self.player.entry_url()).path
        self.request(old, 403)
        self.request(entry, 403, method="HEAD")
        self.request(entry, 403, Origin="http://localhost")
        self.request(entry, 303)
        self.request(entry, 403)
        for headers in ({"Host": "localhost"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Sec-Fetch-Dest": "document"}, {"Cookie": "other=1"}):
            self.request("/api/version", 403, **headers)
        self.request("/tv", 405, method="POST")
        for path in ("/admin", "/api/display", "/disconnected", "/kiosk", "/kiosk/feed",
                     "/api/saved-display?screen=kiosk", "/api/saved-display?screen=tv&screen=kiosk",
                     "/static/uploads/original/secret.jpg", "/web/1.0.0-light.16/static/../ru/tv.html"):
            self.request(path, 404)
        self.assertEqual(self.request("/tv"), self.snapshot.page("ru/tv.html"))
        self.assertEqual(json.loads(self.request("/api/version")), {
            **self.snapshot.version, "local_events": True, "local_generation": 1, "local_revision": self.snapshot.display_revision,
        })
        self.assertEqual(json.loads(self.request("/api/saved-display?screen=tv")),
                         {**self.snapshot.display, "local_events": True, "local_volume": 100, "local_generation": 1,
                          "local_revision": self.snapshot.display_revision})

    def test_kiosk_routes_media_ranges_and_resource_version(self):
        self.request(self.launch("kiosk", "de"), 303)
        self.assertEqual(self.request("/kiosk"), self.snapshot.page("de/home.html"))
        self.assertEqual(self.request("/kiosk/feed"), self.snapshot.page("de/feed.html"))
        self.request("/tv", 404)
        self.request("/api/saved-display?screen=tv", 404)
        self.request("/web/1.0.0-light.17/" + STYLE, 404)
        self.assertEqual(self.request("/web/1.0.0-light.16/" + STYLE), self.snapshot.page(STYLE))
        self.assertEqual(self.request(fixtures.PHOTO), b"cover")
        self.assertEqual(self.request(fixtures.SOUND, method="HEAD"), b"")
        partial = self.request(fixtures.SOUND, 206, stream=True, Range="bytes=1-3")
        self.assertEqual(partial.getheader("Content-Type"), "audio/mpeg")
        self.assertEqual(partial.getheader("Content-Range"), "bytes 1-3/5")
        self.assertEqual(partial.read(), b"oun")
        self.request(fixtures.SOUND, 416, Range="bytes=10-")
        with self.assertRaisesRegex(UpdateError, "wrong_cache_binding"):
            OfflinePlayer(self.snapshot, screen="tv", language="en")

    def test_live_events_interrupted_withdrawal_and_revocation(self):
        self.request(self.launch(), 303)
        streams = [self.request("/api/local-events", stream=True) for _ in range(2)]
        for stream in streams:
            self.assertEqual(stream.readline(), b": ready\n")
            self.assertEqual(stream.readline(), b"\n")
        self.request("/api/local-events", 429)
        self.request("/tv")
        update = self.manifest(2, pages=17, hide=True)
        with self.assertRaises(TimeoutError):
            self.cache.apply(update, Mock(side_effect=TimeoutError))
        self.request(fixtures.SOUND, 503)
        self.player.replace(self.cache.current())
        for stream in streams:
            self.assertEqual(stream.read(24), b"event: changed\ndata: 1\n\n")
        self.request(fixtures.SOUND, 404)
        self.assertEqual([e["id"] for e in json.loads(self.request("/api/saved-display"))["events"]], [2])
        self.player.replace(self.cache.apply(update, self.fetch))
        self.assertIn(b"17px", self.request("/web/1.0.0-light.17/" + STYLE))
        self.player.revoke()
        self.cache.revoke()
        for stream in streams:
            self.assertIn(b"event: revoked\n", stream.read())
        for path in ("/tv", fixtures.OTHER, "/api/version", "/api/saved-display"):
            self.request(path, 410)
        self.assertIn("отозван", self.request("/disconnected").decode())
        with self.assertRaises(UpdateError):
            self.player.entry_url()

    def test_stop_with_open_stream_releases_port(self):
        self.request(self.launch(), 303)
        stream = self.request("/api/local-events", stream=True)
        self.assertEqual(stream.readline(), b": ready\n")
        self.player.stop()
        self.assertFalse(self.player._thread.is_alive())
        with socket.socket() as probe:
            probe.settimeout(1)
            self.assertNotEqual(probe.connect_ex(self.address), 0)
        with self.assertRaises(UpdateError):
            self.player.start()
