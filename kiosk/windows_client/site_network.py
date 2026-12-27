import os
import socket
from contextlib import ExitStack, contextmanager
from ipaddress import IPv4Address

from kiosk.launcher.windows import local_ipv4_addresses
from kiosk.updates.storage import UpdateError, load, require, safe_node, write

from .desktop_settings import save_settings


LOOPBACK = "127.0.0.1"
PENDING = "network-change.json"


def verify_interface(host):
    require(isinstance(host, str), "invalid_address")
    try:
        address = IPv4Address(host)
        require(not (address.is_loopback or address.is_link_local or address.is_unspecified
                     or address.is_multicast or address.is_reserved)
                and host in local_ipv4_addresses(), "invalid_address")
    except (ValueError, OSError):
        raise UpdateError("invalid_address") from None


def available(desktop):
    site = desktop.site
    require(desktop.options.get("role") in ("server", "combined") and site and site.address
            and site.address == (LOOPBACK, desktop.options.get("port"))
            and desktop.options.get("host") == LOOPBACK and site.server.port == site.address[1]
            and not site.server.interrupted, "invalid_mode")
    require(not desktop.window("editor"), "close_editor")
    require(not desktop.exit_locked(), "exit_required")
    require(not desktop.transfer, "switch_in_progress")


@contextmanager
def local_clients(desktop):
    site = desktop.site
    manager = desktop.management.client if desktop.management else site.local_manager()
    clients = [manager]
    if desktop.options["role"] == "combined":
        require(desktop.client and (not desktop.display or desktop.display.client is desktop.client),
                "display_registration_required")
        clients.append(desktop.client)
    with ExitStack() as locks:
        for client in clients:
            locks.enter_context(client._requests)
        require(manager.profile and manager.profile["mode"] == "management"
                and not manager.profile.get("parent_device_id"), "management_denied")
        for client in clients[1:]:
            require(client.profile and client.profile["mode"] in ("tv", "kiosk"), "display_registration_required")
        require(all(client.profile["server_id"] == site.server.server_id for client in clients), "wrong_server")
        yield clients


def move_clients(clients, address):
    for client in clients:
        profile = client.profile
        require(profile, "wrong_server")
        if (profile["host"], profile["port"]) != address:
            updated = client.relocate(*address)
            require(updated and updated["device_id"] == profile["device_id"]
                    and updated["server_id"] == profile["server_id"]
                    and (updated["host"], updated["port"]) == address, "wrong_server")


def finish(desktop, clients, pending):
    pending.unlink()
    desktop.site.manager = clients[0]
    if desktop.display:
        desktop.display.wake.set()


def network_pending(folder):
    return os.path.lexists(folder / "site" / PENDING)


def startup_options(folder, settings):
    if settings.get("role") in ("server", "combined") and network_pending(folder):
        return dict(settings, host=LOOPBACK)
    return settings


def transition(site, clients, host):
    return {"server_id": site.server.server_id, "devices": [client.profile["device_id"] for client in clients],
            "host": host, "port": site.address[1]}


def recover_network(desktop):
    if not network_pending(desktop.folder):
        return
    pending = desktop.folder / "site" / PENDING
    site = desktop.site
    try:
        require(desktop.options.get("role") in ("server", "combined") and desktop.options.get("host") == LOOPBACK
                and site.address == (LOOPBACK, desktop.options["port"]) and site.server.port == site.address[1]
                and not site.server.interrupted, "network_recovery_required")
        info = safe_node(pending)
        require(info.st_size <= 1024 and info.st_nlink == 1, "network_recovery_required")
        change = load(pending)
        with local_clients(desktop) as clients:
            require(isinstance(change, dict) and isinstance(change.get("host"), str)
                    and change == transition(site, clients, change["host"])
                    and all(client.profile["host"] in (LOOPBACK, change["host"])
                            and client.profile["port"] == site.address[1] for client in clients),
                    "network_recovery_required")
            move_clients(clients, site.address)
            save_settings(desktop.settings, desktop.options)
            finish(desktop, clients, pending)
    except Exception:
        raise UpdateError("network_recovery_required") from None


def listen(site, address):
    site.server.stop()
    site.address = None
    site.server.start(*address)
    require(site.server.port == address[1] and not site.server.interrupted, "network_bind_failed")
    site.address = address


def enable_network(desktop, host, username, password):
    available(desktop)
    verify_interface(host)
    site = desktop.site
    server = site.server
    with site.app.app_context():
        database, _ = server._checked_database()
        with server.registration._owner(database, username, password) as (registered, _):
            require(registered["server_id"] == server.server_id, "wrong_server")
    pending = site.home / PENDING
    require(not os.path.lexists(pending), "network_recovery_required")
    with local_clients(desktop) as clients:
        available(desktop)
        original = site.address
        target = host, original[1]
        require(all((client.profile["host"], client.profile["port"]) == original for client in clients),
                "network_recovery_required")
        verify_interface(host)
        try:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(target)
        except OSError:
            raise UpdateError("network_bind_failed") from None
        try:
            write(pending, transition(site, clients, host))
        except OSError:
            raise UpdateError("storage_failed") from None
        announcing = site.broadcast is not None
        site.stop_announcing()
        if site.broadcast is not None:
            pending.unlink()
            raise UpdateError("discovery_stop_failed")
        changed_settings = False
        try:
            try:
                listen(site, target)
            except OSError:
                raise UpdateError("network_bind_failed") from None
            move_clients(clients, target)
            changed_settings = True
            try:
                save_settings(desktop.settings, dict(desktop.options, host=host))
            except OSError:
                raise UpdateError("storage_failed") from None
            finish(desktop, clients, pending)
        except Exception:
            try:
                listen(site, original)
                move_clients(clients, original)
                if changed_settings:
                    save_settings(desktop.settings, desktop.options)
                finish(desktop, clients, pending)
                if announcing:
                    site.announce()
            except Exception:
                raise UpdateError("network_recovery_required") from None
            raise
        desktop.options["host"] = host
        site.discovery_allowed = False
        site.disable_discovery()
        return target
