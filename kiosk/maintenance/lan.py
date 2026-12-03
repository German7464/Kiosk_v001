"""Explicit LAN listener scope and exact, opt-in local peer routing."""
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from kiosk.trust.roles import origin_tls_names


_PRIVATE = tuple(IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
LOOPBACK = '127.0.0.1'
PRIVATE_RANGES = tuple(str(network) for network in _PRIVATE)


def lan_networks(values):
    if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= 16:
        raise ValueError('lan_ipv4_networks_required')
    result = []
    for value in values:
        if not isinstance(value, str) or '/' not in value:
            raise ValueError('lan_ipv4_network_refused')
        network = IPv4Network(value)
        if str(network) != value or not any(network.subnet_of(parent) for parent in _PRIVATE):
            raise ValueError('lan_ipv4_network_refused')
        if value in result:
            raise ValueError('lan_ipv4_network_duplicate')
        result.append(value)
    return tuple(result)


def lan_origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.port or not parsed.hostname
            or value != f'https://{parsed.hostname}:{parsed.port}'):
        raise ValueError('lan_origin_refused')
    ips, names = origin_tls_names(parsed.hostname)
    if ips:
        address = IPv4Address(ips[0])
        if not any(address in parent for parent in _PRIVATE):
            raise ValueError('lan_origin_refused')
    elif '.' not in names[0] or names[0].endswith('.local'):
        raise ValueError('managed_lan_dns_name_required')
    return parsed


def lan_https(value):
    config = value.get('LAN_HTTPS')
    if config is None:
        return (), None
    if not isinstance(config, dict) or set(config) - {'networks', 'local_peer_origin', 'attached'}:
        raise ValueError('lan_https_config_refused')
    peer = config.get('local_peer_origin')
    if peer is not None:
        lan_origin(peer)
    if 'attached' in config:
        if config['attached'] is not True or 'networks' in config or peer is None:
            raise ValueError('lan_attached_config_refused')
        return PRIVATE_RANGES, peer
    return lan_networks(config.get('networks')), peer


def local_peer_route(config, origin, placement_mode):
    # The origin is still the HTTPS/SNI/Host identity. The loopback override is
    # exact, and a relocated issuer or separated placement uses standard routing.
    _, peer = lan_https(config)
    return LOOPBACK if placement_mode == 'combined' and peer == origin else None


def attached_interfaces():
    """Read private IPv4 addresses and netmasks from active Windows adapters."""
    if os.name != 'nt':
        return ()
    powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = r"""
        $ErrorActionPreference = 'Stop'
        $items = @([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
            Where-Object { $_.OperationalStatus -eq 'Up' -and $_.NetworkInterfaceType -notin 'Loopback','Tunnel','Ppp' } |
            ForEach-Object { $_.GetIPProperties().UnicastAddresses } |
            Where-Object { $_.Address.AddressFamily -eq 'InterNetwork' -and $_.IPv4Mask } |
            ForEach-Object { $_.Address.ToString() + '/' + $_.IPv4Mask.ToString() })
        ConvertTo-Json -InputObject $items -Compress
    """
    response = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script],
                              capture_output=True, check=True, timeout=4, creationflags=subprocess.CREATE_NO_WINDOW)
    values = json.loads(response.stdout)
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError('lan_adapter_observation_refused')
    interfaces = (IPv4Interface(value) for value in values)
    return tuple(sorted({(interface.ip, interface.network) for interface in interfaces
                         if any(interface.network.subnet_of(parent) for parent in _PRIVATE)}))


def attached_networks():
    """Use Windows' live adapter addresses and netmasks, with no DNS dependency."""
    return tuple(sorted({network for _, network in attached_interfaces()}))


class AttachedLan:
    """One host-side connected-subnet snapshot for HTTPS and UDP discovery."""

    def __init__(self):
        self.networks = ()

    def refresh(self):
        try:
            self.networks = attached_networks()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.networks = ()

    def run(self, stop):
        while not stop.wait(3):
            self.refresh()

    def allows(self, value):
        try:
            address = IPv4Address(value)
        except (TypeError, ValueError):
            return False
        return str(address) == LOOPBACK or any(address in network for network in self.networks)
