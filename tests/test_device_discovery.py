import time
import unittest
from unittest.mock import Mock

from kiosk.device_transport.discovery import SERVICE, Candidate, Results, discover, service_info


class DiscoveryTests(unittest.TestCase):
    def test_duplicates_address_change_and_withdrawal(self):
        listener = Results(time.monotonic() + 2)
        network = Mock()
        self.assertEqual(listener.candidates(), ())
        records = [service_info(f"192.0.2.{i}", 5443, key * 32, "Школа") for i, key in enumerate("ab", 1)]
        for record in records:
            network.get_service_info.return_value = record
            listener.add_service(network, SERVICE, record.name)
            listener.update_service(network, SERVICE, record.name)
        self.assertEqual(len(listener.candidates()), 2)
        listener.remove_service(network, SERVICE, records[1].name)
        network.get_service_info.return_value = service_info("192.0.2.3", 5445, "a" * 32, "Школа")
        listener.update_service(network, SERVICE, records[0].name)
        self.assertEqual(listener.candidates(), (Candidate("Школа", "a" * 32, "192.0.2.3", 5445),))

    def test_untrusted_fields_timeout_and_name_length(self):
        with self.assertRaises(ValueError):
            discover(-1)
        for host in ("0.0.0.0", "224.0.0.2", "domain.local", "::1"):
            with self.assertRaises(ValueError):
                service_info(host, 5443, "a" * 32, "School")
        record = service_info("192.0.2.1", 5443, "a" * 32, "展" * 120)
        self.assertEqual(record.properties[b"name"].decode(), "展" * 83)
        listener = Results(time.monotonic() + 1)
        network = Mock()
        info = network.get_service_info.return_value
        info.parsed_addresses.return_value = ["192.0.2.1"]
        info.port = 5443
        for txt in ({}, {b"id": b"a" * 32, b"name": None}, {b"id": b"a" * 32, b"name": b"Fake\nSite"},
                    {b"id": b"fake", b"name": b"Site"}, {b"id": b"a" * 32, b"name": b"\xff"}):
            info.properties = txt
            listener.add_service(network, SERVICE, record.name)
        self.assertEqual(listener.candidates(), ())
