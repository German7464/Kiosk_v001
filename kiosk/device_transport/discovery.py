import time
import unicodedata
from dataclasses import dataclass
from ipaddress import IPv4Address

from zeroconf import IPVersion, InterfaceChoice, ServiceBrowser, ServiceInfo, ServiceListener, Zeroconf

from kiosk.updates.storage import HEX, valid_id


SERVICE = "_screenaxis._tcp.local."


@dataclass(frozen=True)
class Candidate:
    name: str
    server_id: str
    host: str
    port: int


def address(value):
    ip = IPv4Address(value)
    if ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise ValueError("Invalid discovery address")
    return str(ip)


def candidate(name, server_id, host, port):
    if (not name or len(name) > 120 or any(unicodedata.category(char).startswith("C") for char in name)
            or not valid_id(server_id, HEX) or type(port) is not int or not 1 <= port <= 65535):
        raise ValueError("Invalid discovery announcement")
    return Candidate(name, server_id, address(host), port)


def service_info(host, port, server_id, name):
    item = candidate(name, server_id, host, port)
    label = name.encode("utf-8")[:250].decode("utf-8", "ignore")
    return ServiceInfo(
        SERVICE, f"screenaxis-{server_id}.{SERVICE}", port=item.port, server=f"screenaxis-{server_id}.local.",
        parsed_addresses=[item.host], properties={"name": label, "id": server_id}, host_ttl=60, other_ttl=60,
    )


def advertise(host, port, server_id, name):
    info = service_info(host, port, server_id, name)
    network = Zeroconf(interfaces=[host], ip_version=IPVersion.V4Only)
    try:
        network.register_service(info)
    except Exception:
        network.close()
        raise
    return network


class Results(ServiceListener):
    def __init__(self, deadline):
        self.deadline = deadline
        self.entries = {}

    def add_service(self, network, kind, key):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or len(self.entries) >= 64 and key not in self.entries:
            return
        info = network.get_service_info(kind, key, timeout=min(600, int(remaining * 1000)))
        self.entries.pop(key, None)
        if info is None:
            return
        try:
            name = info.properties[b"name"].decode("utf-8")
            server_id = info.properties[b"id"].decode("ascii")
            hosts = info.parsed_addresses(IPVersion.V4Only)[:8]
            self.entries[key] = tuple(candidate(name, server_id, host, info.port) for host in hosts)
        except (ValueError, KeyError, AttributeError):
            return

    update_service = add_service

    def remove_service(self, network, kind, key):
        self.entries.pop(key, None)

    def candidates(self):
        items = {item for group in self.entries.values() for item in group}
        return tuple(sorted(items, key=lambda item: (item.name.casefold(), item.host, item.port, item.server_id)))


def discover(timeout=5, *, interface=None):
    if not 0 < timeout <= 60:
        raise ValueError("Invalid discovery timeout")
    interfaces = [address(interface)] if interface is not None else InterfaceChoice.All
    with Zeroconf(interfaces=interfaces, ip_version=IPVersion.V4Only) as network:
        results = Results(time.monotonic() + timeout)
        browser = ServiceBrowser(network, SERVICE, listener=results)
        try:
            time.sleep(timeout)
        finally:
            browser.cancel()
        return results.candidates()
