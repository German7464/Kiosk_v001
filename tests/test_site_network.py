import os
import secrets
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from werkzeug.test import Client

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.management_host import ManagementHost
from kiosk.device_transport.server import DeviceServer
from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.storage import UpdateError, load, write
from kiosk.windows_client import site_network as network
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.desktop_repair import Health
from kiosk.windows_client.desktop_settings import read_settings, save_settings
from kiosk.windows_client.session import DisplaySession
from tools.build_display_lab import prepare


LOCAL = "127.0.0.1"
SECOND = "127.0.0.2"


class InterfaceTests(unittest.TestCase):
    def test_only_a_current_explicit_unicast_interface_is_valid(self):
        forbidden = [None, 42, "", "::", "::1", "localhost", LOCAL, SECOND, "0.0.0.0", "169.254.1.1",
                     "224.0.0.1", "255.255.255.255", "10.1.2.3 ", "10.1.2.3:5443"]
        with patch.object(network, "local_ipv4_addresses", return_value=[*forbidden, "10.1.2.3"]):
            network.verify_interface("10.1.2.3")
            for value in [*forbidden, "10.1.2.4"]:
                with self.subTest(value=value), self.assertRaisesRegex(UpdateError, "invalid_address"):
                    network.verify_interface(value)


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.resources = prepare(Path(temp.name).resolve(), "7" * 40)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "data"
        self.enterContext(patch("kiosk.windows_client.desktop.machine_binding", return_value=b"temporary-machine"))
        self.enterContext(patch("kiosk.device_transport.identity.machine_binding", return_value=b"temporary-machine"))
        self.advertise = self.enterContext(patch("kiosk.windows_client.site.advertise"))
        self.owner = ("admin", secrets.token_urlsafe(27))
        self.validate = self.enterContext(patch.object(network, "verify_interface",
                                                       side_effect=lambda host: self.assertEqual(host, SECOND)))

    def desktop(self):
        result = Desktop(self.resources, self.root, lambda *_: None)
        self.addCleanup(result.stop)
        return result

    def setup_site(self, role="combined"):
        desktop = self.desktop()
        with socket.socket() as sock:
            sock.bind((LOCAL, 0))
            self.port = sock.getsockname()[1]
        desktop.configure(role, "en", LOCAL, self.port, "qt", "Example", *self.owner)
        desktop.resume_server()
        self.original = desktop.options.copy()
        self.pending = desktop.site.home / network.PENDING
        return desktop

    def assert_local(self, desktop):
        self.assertEqual(desktop.options, self.original)
        self.assertEqual(read_settings(desktop.settings), self.original)
        self.assertEqual(desktop.site.address, (LOCAL, self.port))
        self.assertEqual(desktop.site.local_manager().status()["host"], LOCAL)
        if desktop.client:
            self.assertEqual(desktop.client.status()["host"], LOCAL)
        self.assertFalse(self.pending.exists())

    def health(self, desktop):
        state = Health()
        state.desktop = desktop
        state.message = Mock()
        state.t = str
        state.working = state.closing = False
        state.network_due = state.network_failures = 0
        state.watch = SimpleNamespace(exhausted=False)
        state.task = lambda work, done: done(work())
        state.reconnected = lambda result: None
        return state

    def retry(self, desktop):
        self.health(desktop).watch_network()

    def test_combined_preserves_live_player_manager_and_local_registration_after_restart(self):
        desktop = self.setup_site()
        site = desktop.site
        client = desktop.client
        desktop.display = display = DisplaySession(client, desktop.folder / "screens", desktop.keys)
        display.synchronize()
        player = display.player
        snapshot = display.snapshot
        desktop.management = host = ManagementHost(site.local_manager())
        host.start()
        manager = host.client.profile
        display_profile = client.profile
        server_id = site.server.server_id
        key = site.server.public_key
        management_port = host.client.management_port
        self.assertEqual(network.enable_network(desktop, SECOND, *self.owner), (SECOND, self.port))
        self.validate.assert_called_with(SECOND)
        self.assertEqual(site.address, (SECOND, self.port))
        self.assertEqual(site.server.public_key, key)
        self.assertEqual(site.server.server_id, server_id)
        self.assertEqual(site.server.software.local_device, display_profile["device_id"])
        self.assertIs(desktop.management, host)
        self.assertEqual(host.client.management_port, management_port)
        self.assertEqual(host.client.status(), dict(manager, host=SECOND))
        self.assertEqual(client.status(), dict(display_profile, host=SECOND))
        self.assertTrue(display.wake.is_set())
        display.synchronize()
        self.assertIs(display.player, player)
        self.assertIs(display.snapshot, snapshot)
        self.assertFalse(player.interrupted)
        self.assertEqual(read_settings(desktop.settings), dict(self.original, host=SECOND))
        self.assertFalse(self.pending.exists())
        self.advertise.assert_not_called()
        desktop.stop()
        cold = self.desktop()
        cold.client = cold.device()
        cold.resume_server()
        self.assertEqual(cold.site.address, (SECOND, self.port))
        self.assertEqual(cold.site.server.server_id, server_id)
        self.assertEqual(cold.site.server.public_key, key)
        self.assertEqual(cold.client.status(), dict(display_profile, host=SECOND))
        self.assertEqual(cold.site.local_manager().status(), dict(manager, host=SECOND))
        self.assertTrue(cold.client.heartbeat()["generation"])

    def test_server_only_retains_manager_and_requires_separate_discovery_consent(self):
        desktop = self.setup_site("server")
        manager = desktop.site.local_manager().profile
        desktop.site.announce()
        network.enable_network(desktop, SECOND, *self.owner)
        self.assertFalse(desktop.site.discovery_allowed)
        self.assertFalse(desktop.site.discovery_path.exists())
        self.assertIsNone(desktop.client)
        self.assertEqual(desktop.site.local_manager().status(), dict(manager, host=SECOND))
        self.assertEqual(self.advertise.call_count, 1)
        desktop.site.announce()
        self.advertise.assert_called_with(SECOND, self.port, manager["server_id"], "Example")
        with self.assertRaisesRegex(UpdateError, "invalid_mode"):
            network.enable_network(desktop, SECOND, *self.owner)

    def test_device_endpoint_does_not_publish_admin_or_auto_approve_a_new_screen(self):
        desktop = self.setup_site()
        network.enable_network(desktop, SECOND, *self.owner)
        site = desktop.site
        self.assertEqual(site.server._listener.socket.getsockname(), (SECOND, self.port))
        public = Client(site.server._serve)
        self.assertEqual(public.get("/admin/login", base_url=f"https://{SECOND}:{self.port}").status_code, 404)
        session = secrets.token_hex(16)
        self.assertEqual(site.local_manager().manage(session, "GET", "/admin/login")[0], 200)
        with self.assertRaisesRegex(TransportError, "management_denied"):
            desktop.client.manage(session, "GET", "/admin/login")
        remote = DeviceClient(self.root.parent / "unapproved", create=True)
        ticket = remote.begin(*site.address)
        self.assertEqual(ticket.server_id, site.server.server_id)
        self.assertIsNone(remote.profile)
        self.assertIsNotNone(remote.pending)
        remote.cancel()

    def test_refuses_bad_owner_active_editor_lock_and_changed_interface_before_stopping(self):
        desktop = self.setup_site()
        with patch.object(desktop.site.server, "stop", side_effect=AssertionError), \
                patch.object(desktop.site, "local_manager", side_effect=AssertionError):
            with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
                network.enable_network(desktop, SECOND, "admin", "incorrect")
            for method, code in (("window", "close_editor"), ("exit_locked", "exit_required")):
                with patch.object(desktop, method, return_value=True), self.assertRaisesRegex(UpdateError, code):
                    network.enable_network(desktop, SECOND, *self.owner)
        self.validate.side_effect = [None, UpdateError("invalid_address")]
        with self.assertRaisesRegex(UpdateError, "invalid_address"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assert_local(desktop)

    def test_occupied_port_keeps_the_live_listener(self):
        desktop = self.setup_site("server")
        with socket.socket() as occupied, patch.object(desktop.site.server, "stop", side_effect=AssertionError):
            occupied.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            occupied.bind((SECOND, self.port))
            with self.assertRaisesRegex(UpdateError, "network_bind_failed"):
                network.enable_network(desktop, SECOND, *self.owner)
        self.assert_local(desktop)

    def test_bind_failure_after_probe_and_rejected_client_both_restore_loopback(self):
        desktop = self.setup_site()
        server = desktop.site.server
        start = server.start

        def bind(host, port):
            if host == SECOND:
                raise OSError("address lost")
            return start(host, port)

        with patch.object(server, "start", side_effect=bind), self.assertRaisesRegex(UpdateError, "network_bind_failed"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assert_local(desktop)
        with patch.object(desktop.client, "relocate", side_effect=TransportError("wrong_server")), \
                self.assertRaisesRegex(TransportError, "wrong_server"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assert_local(desktop)

    def test_settings_failure_rolls_back_both_local_profiles_and_discovery(self):
        desktop = self.setup_site()
        desktop.site.announce()

        def fail(path, options):
            save_settings(path, options)
            if options["host"] == SECOND:
                raise OSError("storage")

        with patch.object(network, "save_settings", side_effect=fail), self.assertRaisesRegex(UpdateError, "storage_failed"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assert_local(desktop)
        self.assertTrue(desktop.site.discovery_allowed)
        self.assertEqual(load(desktop.site.discovery_path)["host"], LOCAL)
        self.assertEqual(self.advertise.call_count, 2)

    def test_restart_after_interruption_uses_only_saved_endpoint_and_existing_identities(self):
        desktop = self.setup_site()
        keys = desktop.site.local_manager().public_key, desktop.client.public_key
        with patch.object(network, "save_settings", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assertEqual(set(load(self.pending)), {"server_id", "devices", "host", "port"})
        desktop.stop()
        cold = self.desktop()
        cold.client = cold.device()
        self.assertEqual(cold.client.profile["host"], SECOND)
        cold.resume_server()
        self.assert_local(cold)
        self.assertEqual((cold.site.local_manager().public_key, cold.client.public_key), keys)

    def test_interruption_after_settings_write_never_reopens_an_uncommitted_address(self):
        desktop = self.setup_site("server")
        with patch.object(network, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assertEqual(read_settings(desktop.settings)["host"], SECOND)
        desktop.stop()
        cold = self.desktop()
        self.assertEqual(cold.options["host"], LOCAL)
        cold.resume_server()
        self.assert_local(cold)

    def test_recovery_rejects_another_site_without_moving_any_profile(self):
        desktop = self.setup_site("server")
        pending = network.transition(desktop.site, [desktop.site.local_manager()], SECOND)
        write(self.pending, dict(pending, server_id="a" * 32))
        with patch.object(network, "move_clients", side_effect=AssertionError), \
                self.assertRaisesRegex(UpdateError, "network_recovery_required"):
            desktop.resume_server()
        self.assertTrue(self.pending.exists())
        self.assertEqual(desktop.site.address, (LOCAL, self.port))
        with patch("kiosk.windows_client.desktop_repair.save_settings") as save, \
                patch.object(network, "move_clients") as move:
            with self.assertRaisesRegex(UpdateError, "network_recovery_required"):
                self.health(desktop).repair()
            with self.assertRaisesRegex(UpdateError, "network_recovery_required"):
                self.retry(desktop)
            save.assert_not_called()
            move.assert_not_called()
        self.assertEqual(load(self.pending), dict(pending, server_id="a" * 32))
        self.assertEqual(read_settings(desktop.settings), self.original)

    def test_temporary_loss_at_committed_restart_waits_for_selected_address_and_keeps_cache(self):
        desktop = self.setup_site()
        desktop.display = DisplaySession(desktop.client, desktop.folder / "screens", desktop.keys)
        desktop.display.synchronize()
        current = desktop.display.snapshot.generation
        server_id = desktop.site.server.server_id
        network.enable_network(desktop, SECOND, *self.owner)
        desktop.stop()
        cold = self.desktop()
        cold.client = cold.device()
        cold.display = DisplaySession(cold.client, cold.folder / "screens", cold.keys)
        cold.display.restore()
        player = cold.display.player
        with patch.object(DeviceServer, "start", side_effect=OSError("interface unavailable")) as start:
            with self.assertRaises(OSError):
                cold.resume_server()
            start.assert_called_once_with(SECOND, self.port)
        self.assertIsNone(cold.site.address)
        self.assertEqual(cold.display.snapshot.generation, current)
        self.assertEqual(cold.options["host"], SECOND)
        self.retry(cold)
        self.assertEqual(cold.site.address, (SECOND, self.port))
        self.assertEqual(cold.site.server.server_id, server_id)
        self.assertEqual(cold.site.local_manager().status()["host"], SECOND)
        cold.display.synchronize()
        self.assertIs(cold.display.player, player)
        self.assertEqual(cold.display.snapshot.generation, current)

    def test_failed_rollback_is_retried_on_local_address_by_network_watch(self):
        desktop = self.setup_site()
        with patch.object(desktop.site.server, "start", side_effect=OSError("listener unavailable")), \
                self.assertRaisesRegex(UpdateError, "network_recovery_required"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assertIsNone(desktop.site.address)
        self.assertTrue(self.pending.exists())
        self.assertEqual(read_settings(desktop.settings), self.original)
        self.retry(desktop)
        self.assert_local(desktop)

    def test_watch_completes_profile_rollback_with_listener_already_local(self):
        desktop = self.setup_site()
        manager = desktop.site.local_manager()
        relocate = manager.relocate
        keys = manager.public_key, desktop.client.public_key

        def interrupted(host, port):
            if host == LOCAL:
                raise TransportError("offline")
            return relocate(host, port)

        with patch.object(manager, "relocate", side_effect=interrupted), \
                patch.object(network, "save_settings", side_effect=OSError("storage")), \
                self.assertRaisesRegex(UpdateError, "network_recovery_required"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assertTrue(self.pending.exists())
        self.assertEqual(desktop.site.address, (LOCAL, self.port))
        self.assertEqual((manager.profile["host"], desktop.client.profile["host"]), (SECOND, SECOND))
        with patch.object(desktop.site.server, "stop", side_effect=AssertionError), \
                patch.object(desktop.site.server, "start", side_effect=AssertionError):
            self.retry(desktop)
        self.assert_local(desktop)
        self.assertEqual((manager.public_key, desktop.client.public_key), keys)
        self.advertise.assert_not_called()

    def test_running_committed_network_never_switches_on_a_leftover_marker(self):
        desktop = self.setup_site("server")
        network.enable_network(desktop, SECOND, *self.owner)
        site = desktop.site
        marker = network.transition(site, [site.local_manager()], SECOND)
        write(self.pending, marker)
        with patch.object(site.server, "stop", side_effect=AssertionError), \
                patch.object(site.server, "start", side_effect=AssertionError), patch.object(network, "move_clients") as move:
            self.retry(desktop)
            with self.assertRaisesRegex(UpdateError, "network_recovery_required"):
                self.health(desktop).repair()
            move.assert_not_called()
        self.assertEqual(site.address, (SECOND, self.port))
        self.assertEqual(site.local_manager().status()["host"], SECOND)
        self.assertEqual(read_settings(desktop.settings), dict(self.original, host=SECOND))
        self.assertEqual(load(self.pending), marker)
        self.advertise.assert_not_called()

    def test_repair_retries_settings_after_listener_and_profiles_returned_to_local(self):
        desktop = self.setup_site()

        def interrupted(path, settings):
            if settings["host"] == SECOND:
                save_settings(path, settings)
            raise OSError("storage")

        with patch.object(network, "save_settings", side_effect=interrupted), \
                self.assertRaisesRegex(UpdateError, "network_recovery_required"):
            network.enable_network(desktop, SECOND, *self.owner)
        self.assertTrue(self.pending.exists())
        self.assertEqual(read_settings(desktop.settings)["host"], SECOND)
        self.assertEqual(desktop.site.address, (LOCAL, self.port))
        self.assertEqual(desktop.site.local_manager().profile["host"], LOCAL)
        self.assertEqual(desktop.client.profile["host"], LOCAL)
        health = self.health(desktop)
        with patch.object(health, "watch_network"), patch.object(desktop.site.server, "stop", side_effect=AssertionError), \
                patch.object(desktop.site.server, "start", side_effect=AssertionError):
            health.repair()
        health.message.set.assert_called_once_with("site_checked")
        self.assert_local(desktop)
        self.advertise.assert_not_called()
