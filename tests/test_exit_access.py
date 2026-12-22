import os
import secrets
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.features.devices import exit_code
from tests import test_device_transport


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class ExitAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.lab = test_device_transport.TransportTests()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.lab.preferences["mode"] = "kiosk"
        self.device = self.lab.pair()["device_id"]
        self.client = self.lab.client
        self.db = self.lab.lab.db

    def issue(self):
        code, grant = exit_code.new_code()
        with self.db:
            exit_code.assign_code(self.db, self.device, grant)
        return code, grant

    def cold(self):
        return DeviceClient(self.lab.root / "display")

    def test_delivery_online_consumption_acknowledgement_and_explicit_replacement(self):
        generation = self.client.heartbeat()["generation"]
        self.assertFalse(self.client.exit_access.active)
        code, grant = self.issue()
        self.assertNotIn(code, str(exit_code.lookup(self.db, self.device)))
        self.assertTrue(self.client.heartbeat(generation)["unchanged"])
        self.assertEqual(exit_code.status(self.db, self.device), {"id": grant["id"], "state": "pending"})
        self.assertTrue(self.client.exit_access.active)
        self.assertTrue(self.client.heartbeat(generation)["unchanged"])
        self.assertEqual(exit_code.status(self.db, self.device)["state"], "ready")
        cold = self.cold()
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda client: client.exit_access.attempt(code), (self.client, cold)))
        self.assertCountEqual(outcomes, ["accepted", "renew"])
        self.assertTrue(cold.heartbeat(generation)["unchanged"])
        self.assertEqual(exit_code.status(self.db, self.device)["state"], "used")
        self.assertEqual(cold.exit_access.attempt(code), "renew")
        with self.assertRaisesRegex(TransportError, "invalid_request"):
            cold._post("heartbeat", {"generation": generation, "exit_code": {"id": grant["id"], "used": 0}})
        other, _ = self.issue()
        cold.heartbeat(generation)
        self.assertEqual(cold.exit_access.attempt(code), "wrong")
        self.assertEqual(cold.exit_access.attempt(other), "accepted")
        self.assertEqual(self.cold().exit_access.attempt(other), "renew")

    def test_offline_cold_restart_rate_limit_and_expiration(self):
        code, grant = self.issue()
        self.client.heartbeat()
        self.lab.server.stop()
        now = int(time.time())
        with patch("kiosk.features.devices.exit_code.time.time", return_value=now):
            for result in ("wrong", "wrong", "wait"):
                self.assertEqual(self.cold().exit_access.attempt("not a code"), result)
            self.assertEqual(self.cold().exit_access.attempt(code), "wait")
        with patch("kiosk.features.devices.exit_code.time.time", return_value=now + 10):
            self.assertEqual(self.cold().exit_access.attempt(code[:4] + " " + code[4:]), "accepted")
            self.assertEqual(self.cold().exit_access.attempt(code), "renew")
        with patch("kiosk.features.devices.exit_code.time.time", return_value=grant["expires"]):
            state = exit_code.install(None, {**grant, "used": False})
            self.assertEqual(exit_code.consume(state, code)[1], "renew")

    def test_failed_storage_does_not_authorize_or_restore_a_spent_code(self):
        code, _ = self.issue()
        self.client.heartbeat()
        with patch("kiosk.device_transport.exit_access.write", side_effect=OSError):
            self.assertEqual(self.client.exit_access.attempt(code), "unavailable")
        self.assertEqual(self.client.exit_access.attempt(code), "accepted")
        self.client.exit_access.path.unlink()
        cold = self.cold()
        self.assertTrue(cold.exit_access.active)
        cold.heartbeat()
        self.assertEqual(cold.exit_access.attempt(code), "renew")
        with self.assertRaisesRegex(ValueError, "invalid_kiosk"):
            exit_code.assign_code(self.db, secrets.token_hex(16), exit_code.new_code()[1])
