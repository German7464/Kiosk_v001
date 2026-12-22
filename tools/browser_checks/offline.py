import hmac
import os
from contextlib import ExitStack

from flask import Flask, abort, request

from kiosk.core.media import media_path
from kiosk.display_cache import DisplayCache, media_urls, signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, metadata
from kiosk.windows_client.player import OfflinePlayer
from tests.test_page_bundle import PageInstallTests
from tools.seed_story_timeline import seed

from .server import serve_fixture


def run(directory, prepare):
    control = Flask(__name__, static_folder=None)
    control.config["MAX_CONTENT_LENGTH"] = 1024
    with ExitStack() as cleanup:
        pages = PageInstallTests()
        cleanup.callback(pages.doClassCleanups)
        pages.setUpClass()
        cleanup.callback(pages.doCleanups)
        pages.setUp()
        seed(pages.app)
        with pages.app.app_context():
            prepare("pages")

        controls = b":root{--display-controls-ready:1}[data-tv-fullscreen],[data-repeat-post]{border-radius:17px!important}"
        packages = {16: pages.candidate(16).read_bytes(), 17: pages.candidate(17, controls=controls).read_bytes()}
        verify = signed_pages(pages.fixture.keys, {"server": BUNDLED_WEB_VERSION})
        players = {}
        for mode, label in (("tv", "a"), ("kiosk", "b")):
            display = pages.app.test_client().get("/api/display?screen=" + mode + "&include=settings").get_json()
            media = {url: media_path(url, pages.app.config).read_bytes() for url in media_urls(display)}
            bodies = {metadata(body)["sha256"]: body for body in (*media.values(), *packages.values())}
            manifest = {
                "server_id": "1" * 32, "device_id": label * 32, "screen": mode, "display": display,
                "generation": 1, "web_version": "1.0.0-light.16", "pages": metadata(packages[16]),
                "media": {url: metadata(body) for url, body in media.items()},
            }
            cache = DisplayCache(directory / mode, server_id=manifest["server_id"], device_id=manifest["device_id"],
                                 screen=mode, verify_pages=verify)
            cache.apply(manifest, lambda key, start, count: bodies[key][start:start + count])
            player = OfflinePlayer(cache.current(), screen=mode, language="ru", volume=37)
            cleanup.callback(player.stop)
            player.start()
            players[mode] = player, cache, manifest

        @control.post("/<mode>/<action>")
        def command(mode, action):
            if not hmac.compare_digest(request.headers.get("Authorization", ""), os.environ["KIOSK_EDITOR_TEST_PASSWORD"]):
                abort(403)
            player, cache, manifest = players[mode]
            if action == "open":
                return {"entry": player.entry_url()}
            if action == "applied":
                generation, post = player.displayed()
                return {"generation": generation, "post": post}
            if action == "pages":
                manifest.update(generation=2, web_version="1.0.0-light.17", pages=metadata(packages[17]))
                player.replace(cache.apply(manifest, lambda key, start, count: packages[17][start:start + count]))
            elif action == "withdraw":
                manifest.update(generation=3, media={}, display={**manifest["display"], "events": [], "tags": []})
                player.replace(cache.apply(manifest, lambda *_: b""))
            elif action == "revoke":
                player.revoke()
                cache.revoke()
            else:
                abort(404)
            return {"done": True}

        serve_fixture(control, directory)
