"""Shared signed release catalog for the existing platform installers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import time
import zipfile
from pathlib import Path

from .update import _duplicate_guard, version_compare
from kiosk.trust.crypto import SIGNATURE_BYTES, key_id, load_public_spki, verify

CATALOG = 'release.json'
SIGNATURE = 'release.sig'
DOMAIN = b'Kiosk/SoftwareRelease/v1\0'
MAX_CATALOG = 32 * 1024
MAX_FILE = 768 * 1024 * 1024
MAX_RELEASE = 2 * 1024 * 1024 * 1024 - 1024 * 1024
MAX_VALIDITY = 90 * 86400
TARGET_FILES = {
    'windows-host': {'host.zip'},
    'windows-client': {'manifest.json', 'manifest.json.sig', 'kiosk-connect-setup.exe'},
    'android': {'kiosk.apk'},
    'windows-server': {'manifest.json', 'manifest.json.sig', 'kiosk-server-setup.exe'},
}
REQUIRED_TARGETS = {'windows-host', 'windows-client', 'android'}
VERSION = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2,3}')
PACKAGE = re.compile(r'[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+')
DIGEST = re.compile(r'[0-9a-f]{64}')


class ReleaseError(ValueError):
    """Stable refusal reason for tooling and the update control plane."""


def require(condition, reason):
    if not condition:
        raise ReleaseError(reason)


def key_fingerprint(public_key):
    return key_id(_public_spki(public_key))


def _public_spki(public_key):
    if isinstance(public_key, bytes):
        public_key = public_key.decode('ascii')
    return load_public_spki(public_key)


def integer(value, maximum=2**53 - 1):
    return type(value) is int and 0 < value <= maximum


def shape(value, fields):
    return isinstance(value, dict) and value.keys() == fields


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def verify_catalog(raw, signature, public_key, *, now=None):
    """Verify exact bytes before trusting a version, filename or digest."""
    require(len(raw) <= MAX_CATALOG and len(signature) == SIGNATURE_BYTES, 'release_metadata_limit')
    try:
        spki = _public_spki(public_key)
        verify(spki, DOMAIN, raw, signature)
    except (ValueError, TypeError):
        raise ReleaseError('release_signature_refused') from None
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_duplicate_guard)
    except (ValueError, RecursionError):
        raise ReleaseError('release_metadata_invalid') from None
    require(shape(value, {'schema', 'product', 'sequence', 'issued', 'expires',
                          'signer', 'targets'}), 'release_metadata_invalid')
    require(type(value['schema']) is int and value['schema'] == 1
            and value['product'] == 'kiosk', 'release_product_refused')
    require(value['signer'] == key_id(spki), 'release_signer_refused')
    require(all(integer(value[key]) for key in ('sequence', 'issued', 'expires')),
            'release_metadata_invalid')
    now = int(time.time()) if now is None else now
    require(value['issued'] <= now < value['expires']
            and value['expires'] - value['issued'] <= MAX_VALIDITY, 'release_expired_or_future')
    targets = value['targets']
    require(isinstance(targets, dict) and REQUIRED_TARGETS <= targets.keys()
            and targets.keys() <= TARGET_FILES.keys(), 'release_targets_invalid')
    total = 0
    for name, target in targets.items():
        _verify_target(name, target)
        total += sum(entry['size'] for entry in target['files'].values())
    require(total <= MAX_RELEASE, 'release_size_limit')
    return value


def _verify_target(name, target):
    keys = {'version', 'from_version', 'data_schema', 'core_api', 'files'}
    if name == 'android':
        keys |= {'application_id', 'version_code', 'from_version_code', 'apk_signer', 'min_sdk'}
    if name in ('windows-host', 'windows-server'):
        keys.add('modules')
    require(shape(target, keys), 'release_target_metadata_invalid')
    require(integer(target['core_api'], 65535) and integer(target['data_schema'], 65535),
            'release_compatibility_invalid')
    if name == 'android':
        require(_matches(PACKAGE, target['application_id']) and len(target['application_id']) <= 255
                and _matches(DIGEST, target['apk_signer']) and integer(target['min_sdk'], 255)
                and integer(target['version_code'], 2100000000)
                and integer(target['from_version_code'], 2100000000)
                and target['version_code'] > target['from_version_code']
                and all(isinstance(target[key], str) and 0 < len(target[key]) <= 64
                        and target[key].isascii() and target[key].isprintable()
                        for key in ('version', 'from_version')), 'release_apk_identity_invalid')
    else:
        require(_matches(VERSION, target['version']) and _matches(VERSION, target['from_version'])
                and version_compare(target['version'], target['from_version']) > 0,
                'release_version_refused')
    if 'modules' in target:
        modules = target['modules']
        require(shape(modules, {'events'}) and shape(modules['events'], {'version', 'data_version'})
                and all(integer(n, 65535) for n in modules['events'].values()),
                'release_module_compatibility_invalid')
    require(shape(target['files'], TARGET_FILES[name]), 'release_files_invalid')
    for entry in target['files'].values():
        require(shape(entry, {'size', 'sha256'}) and integer(entry['size'], MAX_FILE)
                and _matches(DIGEST, entry['sha256']), 'release_file_metadata_invalid')


def compatibility(target_name, target, installed):
    """Return a stable refusal code or None for an exact supported upgrade."""
    if installed.get('target') != target_name:
        return 'update_wrong_target'
    if installed.get('data_schema') != target['data_schema']:
        return 'update_migration_required'
    if installed.get('core_api') != target['core_api']:
        return 'update_core_api_incompatible'
    if 'modules' in target:
        modules = installed.get('modules')
        if not shape(modules, target['modules'].keys()) or any(
                not isinstance(modules[name], dict)
                or modules[name].get('data_version') != module['data_version']
                for name, module in target['modules'].items()):
            return 'update_module_migration_required'
    if target_name == 'android':
        if installed.get('application_id') != target['application_id']:
            return 'update_wrong_application'
        if installed.get('apk_signer') != target['apk_signer']:
            return 'update_wrong_apk_signer'
        if not integer(installed.get('sdk'), 255) or installed['sdk'] < target['min_sdk']:
            return 'update_android_sdk_incompatible'
        if installed.get('version_code') != target['from_version_code']:
            return 'update_version_incompatible'
    elif installed.get('version') != target['from_version']:
        return 'update_version_incompatible'
    return None


def file_entry(path):
    with Path(path).open('rb') as stream:
        size = Path(path).stat().st_size
        require(integer(size, MAX_FILE), 'release_size_limit')
        return {'size': size, 'sha256': hashlib.file_digest(stream, 'sha256').hexdigest()}


class ReleaseArchive:
    """Only fixed path names and signed sizes may be read from a release ZIP."""

    def __init__(self, archive, public_key, *, now=None):
        self.source = Path(archive).open('rb')
        self.zip = None
        try:
            # The producer writes a classic ZIP without a comment. Check the
            # directory bounds before zipfile allocates its directory buffer.
            length = self.source.seek(0, os.SEEK_END)
            require(length >= 22, 'release_archive_invalid')
            self.source.seek(-22, os.SEEK_END)
            marker, disk, directory_disk, local, count, size, offset, comment = struct.unpack(
                '<4s4H2IH', self.source.read(22))
            require(marker == b'PK\x05\x06' and disk == directory_disk == comment == 0
                    and local == count and count <= 2 + sum(map(len, TARGET_FILES.values()))
                    and size <= 16 * 1024 and offset + size == length - 22,
                    'release_archive_members')
            self.zip = zipfile.ZipFile(self.source)
            members = self.zip.infolist()
            require(len(members) <= 2 + sum(map(len, TARGET_FILES.values())),
                    'release_archive_members')
            require(all(item.compress_type == zipfile.ZIP_STORED
                        and item.compress_size == item.file_size
                        and not item.flag_bits & 1 and not item.is_dir()
                        and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                        for item in members), 'release_archive_unsupported')
            self.entries = {item.filename: item for item in members}
            require(len(self.entries) == len(members) and {CATALOG, SIGNATURE} <= self.entries.keys(),
                    'release_archive_members')
            require(sum(item.file_size for item in members) <= MAX_RELEASE + MAX_CATALOG + SIGNATURE_BYTES
                    and 0 < self.entries[CATALOG].file_size <= MAX_CATALOG
                    and self.entries[SIGNATURE].file_size == SIGNATURE_BYTES, 'release_size_limit')
            self.raw = self.zip.read(CATALOG)
            self.signature = self.zip.read(SIGNATURE)
            self.catalog = verify_catalog(self.raw, self.signature, public_key, now=now)
            self.id = hashlib.sha256(self.raw).hexdigest()
            self.files = {f'{target}/{name}': entry
                          for target, record in self.catalog['targets'].items()
                          for name, entry in record['files'].items()}
            require(self.entries.keys() == self.files.keys() | {CATALOG, SIGNATURE},
                    'release_archive_members')
            require(all(self.entries[name].file_size == entry['size']
                        for name, entry in self.files.items()), 'release_file_size_mismatch')
        except BaseException:
            self.__exit__()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_failure):
        try:
            if self.zip is not None:
                self.zip.close()
        finally:
            self.source.close()

    def verify_files(self, destination=None):
        """Hash streamed bytes, optionally writing into a fresh private directory."""
        if destination is not None:
            destination = Path(destination)
            destination.mkdir()
        for name, entry in self.files.items():
            witness = hashlib.sha256()
            size = 0
            output = None
            try:
                if destination is not None:
                    path = destination / name
                    path.parent.mkdir(exist_ok=True)
                    output = path.open('xb')
                with self.zip.open(self.entries[name]) as stream:
                    while chunk := stream.read(1024 * 1024):
                        size += len(chunk)
                        require(size <= entry['size'], 'release_file_size_mismatch')
                        witness.update(chunk)
                        if output is not None:
                            output.write(chunk)
                require(size == entry['size'] and witness.hexdigest() == entry['sha256'],
                        'release_file_hash_mismatch')
                if output is not None:
                    output.flush()
                    os.fsync(output.fileno())
            finally:
                if output is not None:
                    output.close()
        if destination is not None:
            for name, data in ((CATALOG, self.raw), (SIGNATURE, self.signature)):
                with (destination / name).open('xb') as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
