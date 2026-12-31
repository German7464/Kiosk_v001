import itertools
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from kiosk.database import get_database
from kiosk.device_transport import TransportError
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import BRIDGE, COMPONENTS
from kiosk.updates.page_install import install_pages, page_state, verified_selection
from kiosk.updates.storage import UpdateError, canonical, digest, load, write
from kiosk.windows_client.page_update import inspect_package
from kiosk.windows_client.rollout_panel import recipients, target_lines
from kiosk.windows_client.runtime_package import RELEASE
from kiosk.windows_client.site import LAB_VERSION, ScreenSite, open_device
from kiosk.windows_client.site_trial import ServerTrial
from kiosk.windows_client.site_update import ServerRuntime
from kiosk.windows_client.software_panel import automatic_install
from tools import build_bundle
from tools.build_display_lab import CONTROLS_WEB_VERSION, LabSigner, prepare


NEXT = "1.0.0-light.23"
BASE = BUNDLED_WEB_VERSION
WEB = CONTROLS_WEB_VERSION


@unittest.skipUnless(os.name == "nt", "Windows CNG and DPAPI")
class SiteUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.issuer = LabSigner()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.pc = self.root / "pc"
        self.pc.mkdir()
        self.owner = dict(username="admin", password=secrets.token_urlsafe(24))
        self.runtime_files(self.pc, LAB_VERSION)
        self.runtime = ServerRuntime(self.pc)
        self.resources = self.pc / Path(RELEASE).parent
        self.site = self.start(self.resources)
        self.installation = self.site.installation
        self.service = self.site.server.software
        self.device = open_device(self.root / "screen")
        self.site.pair_local(self.device, **self.owner, mode="tv", language="de", volume=29)
        self.remote = open_device(self.root / "phone")
        post = self.remote._post
        with patch.object(self.remote, "_post", lambda action, data: post(action, {**data, "platform": "android"})):
            self.remote.begin(*self.site.address)
        self.site.pair_local(self.remote, **self.owner, mode="tv", language="en", volume=55)
        self.source = self.installation.active()
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        inventory = self.runtime_files(self.candidate, NEXT)
        self.server = self.root / "server.zip"
        build_bundle.pack_site(self.candidate, self.server, [LAB_VERSION], inventory)
        self.path = self.root / "update.kiosk-update"
        self.spec = {
            "server": {"path": self.server, "version": NEXT, "requires": {}},
            "pages": {"path": self.pc / "controls.kiosk-update", "version": WEB, "requires": {"server": BRIDGE}},
        }
        for name in ("windows", "android"):
            file = self.root / name
            file.write_bytes(name.encode() * 50)
            self.spec[name] = {"path": file, "version": NEXT, "requires": {"server": LAB_VERSION}}

    def runtime_files(self, root, version):
        assets = prepare(root, version[-1] * 40, server=version, issuer=self.issuer)
        (root / RELEASE).parent.parent.mkdir()
        assets.rename((root / RELEASE).parent)
        (root / "ScreenAxis.exe").write_bytes(b"fixture")
        return {p.relative_to(root): digest(p) for p in [root / "ScreenAxis.exe", *(root / RELEASE).parent.iterdir()]}

    def start(self, resources):
        site = ScreenSite(self.runtime.site.root, resources)
        self.addCleanup(site.stop)
        site.setup("Local", **self.owner, language="en", host="127.0.0.1", port=getattr(self, "port", 0))
        self.port = site.address[1]
        return site

    def bundle(self, names=COMPONENTS):
        if names == ("pages",):
            return inspect_package(self.installation, self.spec["pages"]["path"])
        spec = {name: self.spec[name] for name in names}
        manifest = build_bundle.prepare(spec, self.issuer.key)
        self.path.unlink(missing_ok=True)
        build_bundle.pack(spec, manifest, self.issuer.sign(canonical(manifest)), self.issuer.keys, self.path)
        return inspect_package(self.installation, self.path)

    def stage(self, review, **owner):
        rows = recipients(self.site, review)
        with self.site.app.app_context():
            self.runtime.stage_site(self.service, get_database(), self.path, review, rows, **(owner or self.owner))

    def test_every_subset_and_server_preflight(self):
        for count in range(1, 5):
            for names in itertools.combinations(COMPONENTS, count):
                with self.subTest(names=names):
                    review = self.bundle(names)
                    self.assertEqual(set(review.order), set(names))
                    self.assertEqual(len(recipients(self.site, review) or {}), len(set(names) & {"android", "windows"}))
        self.spec["server"]["requires"] = {"pages": NEXT}
        with self.assertRaisesRegex(UpdateError, "missing_bundle_dependency"):
            self.bundle()
        self.spec["server"]["requires"] = {}
        with patch("kiosk.updates.package.shutil.disk_usage") as space:
            space.return_value.free = 1
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                self.bundle()
        review = self.bundle()
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            self.stage(review, username="admin", password="wrong")
        self.bundle(("server",))
        with self.assertRaisesRegex(UpdateError, "package_changed"):
            self.stage(review)
        with ZipFile(self.path) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        for name in ("manifest.sig", "parts/server"):
            with ZipFile(self.path, "w") as archive:
                for key, data in parts.items():
                    archive.writestr(key, bytes(len(data)) if key == name else data)
            with self.assertRaisesRegex(UpdateError, "page_check_failed"):
                inspect_package(self.installation, self.path)
        self.assertEqual(self.installation.active(), self.source)
        self.assertFalse(self.runtime.path.exists())

    def test_restart_after_commit_and_offline_platform_resume(self):
        for name in ("windows", "android"):
            self.spec[name]["requires"] = {"pages": WEB, "server": NEXT}
        review = self.bundle()
        self.stage(review)
        self.path.unlink()
        self.assertFalse(self.service.available)
        self.site.stop()
        first = self.runtime.launch()
        second = ServerRuntime(self.pc).launch()
        self.assertNotEqual(first.challenge, second.challenge)
        site = self.start(second.path.parent / Path(RELEASE).parent)
        service = site.server.software
        with self.assertRaisesRegex(UpdateError, "wrong_trial"):
            self.runtime.acknowledge(first, service)
        with patch.object(service, "save", side_effect=OSError("interruption")), self.assertRaises(OSError):
            self.runtime.acknowledge(second, service)
        self.assertEqual(self.runtime.state()["pending"]["phase"], "delivery")
        self.assertFalse(service.available)
        site.stop()
        launch = self.runtime.launch()
        self.assertFalse(launch.challenge)
        site = self.start(launch.path.parent / Path(RELEASE).parent)
        service = site.server.software
        self.runtime.continue_delivery(service)
        self.assertEqual(self.device.heartbeat()["web_version"], WEB)
        self.assertEqual(self.device.software(LAB_VERSION, BASE), {})
        with site.app.app_context():
            db = get_database()
            operation = service.status(db)["id"]
            self.assertEqual(self.device.software(LAB_VERSION, WEB)["part"], "windows")
            self.assertEqual(self.device.software_chunk(operation, 0, 7), b"windows")
            report = {"id": operation, "state": "launched", "received": 350, "reason": ""}
            self.device.software(NEXT, WEB, report=report)
            self.assertEqual(self.device.software(NEXT, WEB), {})
            self.assertFalse(service.status(db)["closed"])
            self.runtime.continue_delivery(service)
            self.assertEqual(self.remote.heartbeat()["web_version"], WEB)
            self.assertEqual(self.remote.software(LAB_VERSION, WEB)["part"], "android")
            self.assertEqual(self.remote.software_chunk(operation, 0, 7), b"android")
            self.remote.software(NEXT, WEB, report=report)
            self.assertTrue(service.status(db)["closed"])
        self.assertEqual(self.installation.active()["slot"], self.source["slot"])
        self.assertEqual(self.runtime.launch(), launch)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            self.bundle(("server",))

    def test_failed_launch_restores_prior_pages_without_rewinding_data(self):
        self.spec["server"]["requires"] = {"pages": WEB}
        self.stage(self.bundle(("android", "server", "pages")))
        self.site.stop()
        launch = self.runtime.launch()
        site = self.start(launch.path.parent / Path(RELEASE).parent)
        self.assertEqual(self.device.heartbeat()["web_version"], WEB)
        with site.app.app_context(), get_database() as db:
            from kiosk.features.devices import feeds

            post = db.execute("INSERT INTO events(title,status,created_at,updated_at) VALUES ('Later','active','now','now')").lastrowid
            feeds.write_placement(db, post, 1, 0)
        site.stop()
        self.assertTrue(self.runtime.failed_launch(launch))
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertEqual(self.installation.active(), self.source)
        site = self.start(self.resources)
        self.assertEqual(verified_selection(self.installation, self.source, page_state(self.installation))[0], BASE)
        self.assertEqual(page_state(self.installation)["highest"], WEB)
        (self.installation.state / "pages/current.json").unlink()
        self.assertEqual(page_state(self.installation)["highest"], WEB)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            self.bundle(("pages",))
        with site.app.app_context():
            self.assertEqual(get_database().execute("SELECT title FROM events").fetchone()[0], "Later")
            self.assertEqual(feeds.placement(get_database(), post), 0)
            self.assertEqual(feeds.feed(get_database(), self.device.profile["device_id"]), ((post, 1),))
        self.assertEqual(self.device.status()["volume"], 29)
        self.assertFalse(site.server.software.available)

    def test_server_only_rejects_staging_damage_then_confirms(self):
        review = self.bundle(("server",))
        self.stage(review)
        slot = self.runtime.state()["pending"]["slot"]
        (self.runtime.home / slot / "program/ScreenAxis.exe").write_bytes(b"damaged")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.stage(review)
        self.site.stop()
        launch = self.runtime.launch()
        site = self.start(launch.path.parent / Path(RELEASE).parent)
        self.assertEqual(site.local_manager().status()["server_version"], NEXT)
        self.runtime.acknowledge(launch, site.server.software)
        self.assertTrue(load(site.server.software.path)["closed"])
        self.assertEqual(self.device.heartbeat()["web_version"], BASE)
        self.assertEqual(self.runtime.launch().slot, launch.slot)
        site.stop()
        launch.path.write_bytes(b"damaged")
        self.assertEqual(self.runtime.launch().path.read_bytes(), b"fixture")
        (launch.path.parent.parent / "runtime.zip").write_bytes(b"damaged")
        with self.assertRaisesRegex(UpdateError, "payload_hash_mismatch"):
            self.runtime.launch()

    def test_damaged_candidate_plan_restores_source_before_and_during_trial(self):
        self.stage(self.bundle(("server",)))
        self.site.stop()
        state = self.runtime.state()
        slot = state["pending"]["slot"]
        path = self.runtime.home / slot / "plan.json"
        plan = load(path)
        stamp = self.installation.root / "display-site.json"
        for field in ("manifest", "signature", "closed", "paused", "devices", "null", "nested"):
            with self.subTest(field=field):
                self.installation.commit(self.source)
                write(stamp, self.source)
                write(self.runtime.path, state)
                write(path, plan)
                if field in ("signature", "null", "nested"):
                    self.assertTrue(self.runtime.launch().challenge)
                    self.assertEqual(self.installation.active()["version"], NEXT)
                if field == "nested":
                    path.write_bytes(b"[" * 2000 + b"]" * 2000)
                else:
                    write(path, None if field == "null" else {key: value for key, value in plan.items() if key != field})
                self.assertEqual(self.runtime.launch(), self.runtime.original)
                self.assertEqual(self.runtime.state(), {"active": None, "pending": None, "error": "software_rollback"})
                self.assertEqual(self.installation.active(), self.source)
                self.assertEqual(load(stamp), self.source)
                self.assertEqual(self.runtime.launch(), self.runtime.original)

    def test_staging_restores_missing_stamp_only_after_verifying_active_program(self):
        self.stage(self.bundle(("server",)))
        self.site.stop()
        current = self.runtime.launch()
        self.site = self.start(current.path.parent / Path(RELEASE).parent)
        self.service = self.site.server.software
        self.runtime.acknowledge(current, self.service)
        active = self.installation.active()
        later = "1.0.0-light.24"
        program = self.root / "later"
        program.mkdir()
        package = self.root / "later.zip"
        build_bundle.pack_site(program, package, [NEXT], self.runtime_files(program, later))
        self.spec["server"].update(path=package, version=later)
        review = self.bundle(("server",))
        stamp = self.installation.root / "display-site.json"
        stamp.unlink()
        original = current.path.read_bytes()
        current.path.write_bytes(b"damaged")
        with self.assertRaisesRegex(UpdateError, "damaged_runtime"):
            self.stage(review)
        self.assertFalse(stamp.exists())
        self.assertIsNone(self.runtime.state()["pending"])
        current.path.write_bytes(original)
        self.stage(review)
        self.assertEqual(load(stamp), active)
        self.site.stop()
        trial = self.runtime.launch()
        self.assertEqual(trial.version, later)
        self.assertTrue(self.runtime.failed_launch(trial))
        self.assertEqual(self.runtime.launch().slot, current.slot)
        self.assertEqual(self.installation.active(), active)

    def test_trial_can_restore_the_server_without_overwriting_two_damaged_web_records(self):
        self.spec["server"]["requires"] = {"pages": WEB}
        self.stage(self.bundle(("server", "pages")))
        self.site.stop()
        launch = self.runtime.launch()
        for name in ("current.json", "selection.json"):
            (self.installation.state / "pages" / name).write_bytes(b"damaged")
        self.assertTrue(self.runtime.failed_launch(launch))
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertEqual(self.installation.active(), self.source)
        self.start(self.resources)
        self.assertEqual(self.device.heartbeat()["web_version"], BASE)
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            self.bundle(("pages",))

    def test_server_first_rejects_signed_pages_for_another_renderer(self):
        from kiosk.features.api.pages import metadata
        from kiosk.updates.storage import decode

        with ZipFile(self.spec["pages"]["path"]) as archive:
            content = self.root / "incoming.zip"
            content.write_bytes(archive.read("parts/pages"))
        with ZipFile(content) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = decode(files["web.json"])
        script = "static/js/display_pages.js"
        files[script] += b"\n"
        manifest["files"][script] = metadata(files[script])
        files["web.json"] = canonical(manifest)
        with ZipFile(content, "w") as archive:
            for name, body in files.items():
                archive.writestr(name, body)
        spec = {"pages": {"path": content, "version": WEB, "requires": {"server": NEXT}}}
        signed = build_bundle.prepare(spec, self.issuer.key)
        page = self.root / "foreign.kiosk-update"
        build_bundle.pack(spec, signed, self.issuer.sign(canonical(signed)), self.issuer.keys, page)
        self.spec["pages"].update(path=page, requires=spec["pages"]["requires"])
        with self.assertRaisesRegex(UpdateError, "page_check_failed"):
            self.bundle(("server", "pages"))
        self.assertFalse(self.runtime.path.exists())

    def test_server_first_checks_pages_against_signed_target_resources(self):
        from kiosk.updates.page_install import render_reference

        def prior_renderer(version, controls):
            expected = render_reference(version, controls)
            expected["files"]["static/js/display_pages.js"]["sha256"] = "0" * 64
            return expected

        package = self.spec["pages"]["path"]
        content = self.root / "web.zip"
        with ZipFile(package) as archive:
            content.write_bytes(archive.read("parts/pages"))
        requires = {"server": NEXT}
        spec = {"pages": {"path": content, "version": WEB, "requires": requires}}
        manifest = build_bundle.prepare(spec, self.issuer.key)
        page = self.root / "target.kiosk-update"
        build_bundle.pack(spec, manifest, self.issuer.sign(canonical(manifest)), self.issuer.keys, page)
        self.spec["pages"].update(path=page, requires=requires)
        with patch("kiosk.updates.page_install.render_reference", side_effect=prior_renderer):
            review = self.bundle(("server", "pages"))
            self.assertEqual(review.order, ("server", "pages"))
            self.stage(review)
            self.site.stop()
            launch = self.runtime.launch()
            self.assertIsNone(page_state(self.installation)["current"])
        site = self.start(launch.path.parent / Path(RELEASE).parent)
        self.assertEqual(self.runtime.prepare_trial(launch), WEB)
        self.assertEqual(self.device.heartbeat()["web_version"], WEB)
        with self.assertRaisesRegex(UpdateError, "wrong_trial"):
            self.runtime.acknowledge(launch, site.server.software, rendered=lambda: BASE)
        self.assertEqual(self.runtime.state()["pending"]["phase"], "trial")
        self.assertFalse(site.server.software.available)
        self.runtime.acknowledge(launch, site.server.software, rendered=lambda: WEB)
        self.assertEqual(self.device.heartbeat()["web_version"], WEB)

    def test_server_only_refuses_unintended_web_fallback(self):
        review = self.bundle(("pages",))
        install_pages(self.installation, self.spec["pages"]["path"], review, **self.owner)
        self.stage(self.bundle(("server",)))
        self.site.stop()
        launch = self.runtime.launch()
        site = self.start(launch.path.parent / Path(RELEASE).parent)
        with patch("kiosk.windows_client.site_update.verified_selection", return_value=(BASE, None)):
            with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
                self.runtime.acknowledge(launch, site.server.software)
        site.stop()
        self.assertTrue(self.runtime.failed_launch(launch))
        self.assertEqual(verified_selection(self.installation, self.source, page_state(self.installation))[0], WEB)

    def interrupted_activation(self, after=False, damaged=False):
        review = self.bundle(("android", "pages"))
        if after:
            original = self.service.save

            def interrupt(plan):
                if not plan["paused"]:
                    raise SystemExit
                original(plan)

            failure = patch.object(self.service, "save", interrupt)
        else:
            failure = patch("kiosk.device_transport.rollout.activate_pages", side_effect=SystemExit)
        with self.site.app.app_context(), failure, self.assertRaises(SystemExit):
            self.service.begin(get_database(), self.path, review, **self.owner)
        self.site.stop()
        self.path.unlink()
        plan = load(self.service.path)
        self.assertTrue(plan["paused"])
        if damaged:
            (self.service.root / plan["id"] / "pages").write_bytes(b"broken")
        site = self.start(self.resources)
        service = site.server.software
        with site.app.app_context():
            status = service.status(get_database())
            self.assertEqual(status["id"], plan["id"])
            self.assertEqual(status["paused"], damaged)
            if damaged:
                self.assertEqual(next(iter(status["devices"].values()))["state"], "error")
                self.assertEqual(self.remote.heartbeat()["web_version"], BASE)
                self.assertEqual(self.remote.software(LAB_VERSION, BASE), {})
                return
            self.assertEqual(self.remote.heartbeat()["web_version"], WEB)
            self.assertEqual(self.remote.software(LAB_VERSION, WEB)["part"], "android")
            service.control(get_database(), plan["id"], "pause", **self.owner)
        site.stop()
        site = self.start(self.resources)
        self.assertTrue(load(site.server.software.path)["paused"])
        self.assertEqual(self.remote.software(LAB_VERSION, WEB), {})

    def test_review_marks_offline_and_previous_versions(self):
        window = Mock()
        window.desktop.site = self.site
        window.t.side_effect = lambda value: value
        review = self.bundle(("windows",))
        rows = recipients(self.site, review)
        with patch("kiosk.windows_client.rollout_panel.screen_statuses", return_value=[]):
            self.assertIn("rollout_offline", next(target_lines(window, review, rows)))
        with self.site.app.app_context():
            self.service.begin(get_database(), self.path, review, **self.owner)
        self.device.heartbeat()
        self.assertEqual(self.device.software(NEXT, BASE), {})
        line = next(target_lines(window, review, rows))
        self.assertIn("rollout_current", line)
        self.assertIn(NEXT, line)
        self.assertNotIn("rollout_offline", line)

    def test_recover_before_web_activation(self):
        self.interrupted_activation()

    def test_recover_after_web_activation(self):
        self.interrupted_activation(after=True)

    def test_recovery_refuses_damaged_web(self):
        self.interrupted_activation(damaged=True)


class MaintenanceTests(unittest.TestCase):
    def test_combined_trial_waits_for_the_selected_web_and_a_current_render_receipt(self):
        trial = ServerTrial.__new__(ServerTrial)
        trial.runtime = Mock()
        trial.runtime.prepare_trial.return_value = WEB
        trial.launch = SimpleNamespace(version=NEXT)
        trial.deadline = float("inf")
        trial.expected_web = None
        display, site = Mock(), Mock()
        display.snapshot = SimpleNamespace(generation=7, applied=True, version={"web_version": BASE})
        display.player.displayed.return_value = (7, 1)
        display.profile = {"server_version": LAB_VERSION}
        site.local_manager.return_value.status.return_value = {"mode": "management", "server_version": NEXT}
        trial.window = SimpleNamespace(role="combined", desktop=SimpleNamespace(display=display, site=site),
                                       trial=True, closing=False, working=False, root=Mock(), launcher_ready=False, form_id=None,
                                       task=lambda action, done: done(action()), pages_update=Mock())
        trial.poll()
        trial.runtime.prepare_trial.assert_not_called()
        trial.window.launcher_ready = True
        trial.poll()
        trial.runtime.prepare_trial.assert_called_once_with(trial.launch)
        display.wake.set.assert_called_once()
        trial.poll()
        display.profile["server_version"] = NEXT
        trial.poll()
        display.snapshot.version["web_version"] = WEB
        display.snapshot.generation += 1
        trial.poll()
        display.player.displayed.return_value = (8, 1)
        display.snapshot.applied = False
        trial.poll()
        self.assertTrue(trial.window.trial)
        trial.runtime.acknowledge.assert_not_called()
        display.snapshot.applied = True
        trial.window.launcher_ready = False
        trial.poll()
        trial.runtime.acknowledge.assert_not_called()
        trial.window.launcher_ready = True
        trial.poll()
        trial.runtime.acknowledge.assert_called_once_with(trial.launch, site.server.software, rendered=trial.rendered_web)
        self.assertFalse(trial.window.trial)
        trial.window.pages_update.assert_called_once()

    def test_trial_confirmation_keeps_a_protected_exit_prompt_open(self):
        trial = ServerTrial.__new__(ServerTrial)
        trial.runtime = Mock()
        trial.launch = SimpleNamespace(version=NEXT)
        trial.deadline = float("inf")
        trial.expected_web = WEB
        display, site = Mock(), Mock()
        display.snapshot = SimpleNamespace(generation=7, applied=True, version={"web_version": WEB})
        display.player.displayed.return_value = (7, None)
        display.profile = {"server_version": NEXT}
        site.local_manager.return_value.status.return_value = {"mode": "management", "server_version": NEXT}
        trial.window = SimpleNamespace(role="combined", desktop=SimpleNamespace(display=display, site=site),
                                       trial=True, closing=False, working=False, root=Mock(), launcher_ready=True,
                                       task=lambda action, done: done(action()), pages_update=Mock(), form_id="exit")
        trial.poll()
        trial.runtime.acknowledge.assert_called_once_with(trial.launch, site.server.software, rendered=trial.rendered_web)
        self.assertFalse(trial.window.trial)
        trial.window.pages_update.assert_not_called()
        self.assertEqual(trial.window.form_id, "exit")

    def test_interrupted_automatic_install_shows_the_same_reason_without_stopping_the_display(self):
        window = Mock()
        desktop = window.desktop
        desktop.options = {"role": "display"}
        desktop.site = desktop.transfer = None
        desktop.window.return_value = None
        updates = desktop.display.software
        updates.phase = "software_approval"
        updates.interrupted.return_value = False
        updates.thread = None
        updates.runtime.state.return_value = {"pending": {"phase": "approval"}}

        def disconnected(display, pending):
            updates.phase = "software_paused"
            raise TransportError("unknown_operation", 404)

        updates.approve.side_effect = disconnected
        window.task.side_effect = lambda action, then: action()
        with self.assertRaisesRegex(UpdateError, "software_paused"):
            automatic_install(window)
        desktop.stop.assert_not_called()
        window.exit.assert_not_called()

    def test_signed_restart_preserves_exit_lock_and_defers_for_editor(self):
        window = Mock()
        desktop = window.desktop
        desktop.options = {"role": "display"}
        desktop.site = desktop.transfer = None
        desktop.exit_locked.return_value = True
        updates = desktop.display.software
        updates.phase = "software_approval"
        updates.interrupted.return_value = False
        updates.thread = None
        updates.runtime.state.side_effect = [{"pending": {"phase": phase}} for phase in ("approval", "restart")]
        desktop.window.return_value = True
        automatic_install(window)
        window.task.assert_not_called()
        desktop.window.return_value = False

        def run(action, then=None):
            result = action()
            if then:
                then(result)

        window.task.side_effect = run
        automatic_install(window)
        updates.approve.assert_called_once()
        desktop.stop.assert_called_once()
        self.assertTrue(desktop.exit_locked())
        desktop.leave_kiosk.assert_not_called()
        window.exit.assert_not_called()

def subset_trial(names):
    def install(self):
        review = self.bundle(names)
        site = self.site
        if review.pages_only:
            install_pages(self.installation, self.spec["pages"]["path"], review, **self.owner)
        elif "server" in names:
            self.stage(review)
            self.site.stop()
            self.path.unlink()
            launch = self.runtime.launch()
            site = self.start(launch.path.parent / Path(RELEASE).parent)
            self.assertEqual(site.local_manager().status()["server_version"], NEXT)
            self.runtime.acknowledge(launch, site.server.software)
        else:
            with site.app.app_context():
                self.service.begin(get_database(), self.path, review, **self.owner)
        pages = WEB if "pages" in names else BASE
        self.assertEqual(self.installation.active()["version"], NEXT if "server" in names else LAB_VERSION)
        for platform, client in (("android", self.remote), ("windows", self.device)):
            self.assertEqual(client.heartbeat()["web_version"], pages)
            offer = client.software(LAB_VERSION, pages)
            if platform not in names:
                self.assertEqual(offer, {})
                continue
            self.assertEqual(offer["part"], platform)
            payload = self.spec[platform]["path"].read_bytes()
            self.assertEqual(client.software_chunk(offer["id"], 0, len(payload)), payload)
            report = {"id": offer["id"], "state": "launched", "received": len(payload), "reason": ""}
            client.software(NEXT, pages, report=report)
            self.assertEqual(client.software(NEXT, pages), {})
        self.assertFalse(site.server.software.available)

    return install


for size in range(1, len(COMPONENTS) + 1):
    for subset in itertools.combinations(COMPONENTS, size):
        setattr(SiteUpdateTests, "test_apply_" + "_".join(subset), subset_trial(subset))
