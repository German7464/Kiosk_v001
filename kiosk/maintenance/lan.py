"""Explicit LAN listener scope and exact, opt-in local peer routing."""
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import urlsplit

from kiosk.trust.roles import origin_tls_names


_PRIVATE = tuple(IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
LOOPBACK = '127.0.0.1'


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
    if not isinstance(config, dict) or set(config) - {'networks', 'local_peer_origin'}:
        raise ValueError('lan_https_config_refused')
    peer = config.get('local_peer_origin')
    if peer is not None:
        lan_origin(peer)
    return lan_networks(config.get('networks')), peer


def local_peer_route(config, origin, placement_mode):
    # The origin is still the HTTPS/SNI/Host identity. The loopback override is
    # exact, and a relocated issuer or separated placement uses standard routing.
    _, peer = lan_https(config)
    return LOOPBACK if placement_mode == 'combined' and peer == origin else None
