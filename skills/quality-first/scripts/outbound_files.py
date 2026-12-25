"""Bounded, local-only inspection. Reports contain positions and rule IDs, not input text."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import unicodedata
import zipfile

from boundary import require, unique
from privacy import classify

TEXT_LIMIT = 2 * 1024**2
TOTAL_LIMIT = 16 * 1024**2
ITEM_LIMIT = 512
PRIVATE_DIRS = {'.git', '.ssh', '.aws', '.gnupg', '.quality-first', '.uma', '.env',
                '.secrets', 'secrets', 'private-data', 'test-results', 'playwright-report',
                'screenshots', 'browser-profile', 'raw-evidence', 'node_modules', 'real-data',
                'test-data-private', 'test-data-raw', 'user-data', 'user_data', '.auth', '.kube'}
PRIVATE_NAMES = {'.npmrc', '.pypirc', '.netrc', '.git-credentials', '.envrc', 'credentials',
                 'id_rsa', 'id_ed25519', 'id_dsa', 'id_ecdsa', 'auth.json', 'credentials.json',
                 'cookies.txt', 'cookies.json', 'cookie.jar', 'storagestate.json', 'local.properties',
                 'storage-state.json', 'storage_state.json', 'secrets.json', '.dev.vars', '.env.local',
                 'secret.json', 'secrets.yaml', 'secrets.yml', 'service-account.json', 'google-services.json'}
PRIVATE_STEM = re.compile(r'^(?:private[._-]?key|real[._-]?(?:users?|customers?|data)|'
                          r'prod(?:uction)?[._-]?(?:users?|data)|id_(?:dsa|rsa|ed25519|ecdsa)|'
                          r'api[._-]?keys?|passwords?|tokens?|screenshot|recording)(?:[._-]|$)')
PRIVATE_SUFFIX = re.compile(r'\.(?:db|sqlite3?|db3)(?:-wal|-shm|-journal)?$|'
                            r'\.(?:pem|p12|pfx|key|jks|keystore|log|har|pcap|pcapng|trace|'
                            r'jsonl|bak|dump|dmp|sql|mobileprovision|session|kdbx|xcresult|'
                            r'csv|tsv|xls[xm]?|parquet|tar|tgz|gz|bz2|xz|rar|7z|mov|mp4|webm|heic)$')
PRIVATE_FIELDS = {'raw', 'independentraw', 'stdout', 'stderr', 'base64', 'trace', 'screenshots',
                  'cookies', 'storagestate', 'phone', 'mobile', 'telephone', 'email', '身份证', '手机',
                  '手机号', '电话', '邮箱', 'personaltestdata', 'realuserdata', 'sessiondata'}


class Stale(ValueError):
    pass


def _private_component(filename):
    return (filename in PRIVATE_DIRS or filename in PRIVATE_NAMES
            or filename.startswith(('.env.', '.dev.vars.', 'service-account-', 'firebase-adminsdk-'))
            or PRIVATE_STEM.match(filename) is not None
            or PRIVATE_SUFFIX.search(filename) is not None)


def private_path(name):
    return any(_private_component(part) for part in unicodedata.normalize('NFKC', name).casefold().split('/'))


def path_rules(name):
    rules = classify(name)
    if '/' in name:
        for part in name.split('/'):
            rules.update(classify(part))
    if private_path(name):
        rules.add('PRIVATE_FILE')
    return rules


def safe_name(name):
    canonical = unicodedata.normalize('NFKC', name).casefold()
    require(canonical.isprintable() and '\\' not in canonical and ':' not in canonical)
    require(all(part and part not in ('.', '..') and part == part.rstrip(' .')
                for part in canonical.split('/')))
    return canonical


def invalid_constant(value):
    raise ValueError('INVALID_JSON')


def json_rules(text):
    data = json.loads(text, object_pairs_hook=unique, parse_constant=invalid_constant)
    pending = [data]
    found = set()
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                normalized = re.sub(r'[ _-]', '', unicodedata.normalize('NFKC', key).casefold())
                if normalized in PRIVATE_FIELDS:
                    found.add('PRIVATE_DATA')
                pending.extend((key, value))
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str):
            item.encode('utf-8')  # Unpaired escaped surrogate: no reliable text representation.
            found.update(classify(item))
    return found


def zip_entries(data):
    """Accept only a reproducible, flat-stream ZIP; rebuild to catch hidden bytes."""
    require(len(data) >= 22)
    sig, disk, start, count, total, size, offset, comment = struct.unpack('<4s4H2IH', data[-22:])
    require(sig == b'PK\x05\x06' and disk == start == comment == 0 and 0 < count == total <= ITEM_LIMIT)
    require(size + offset == len(data) - 22 and size <= 512 * 1024)
    rebuilt = io.BytesIO()
    names = set()
    with zipfile.ZipFile(io.BytesIO(data)) as reader, zipfile.ZipFile(rebuilt, 'w') as writer:
        require(len(reader.infolist()) == count and not reader.comment)
        for index, info in enumerate(reader.infolist(), 1):
            name = safe_name(info.orig_filename)
            require(name not in names and info.filename == info.orig_filename)
            names.add(name)
            require(not info.extra and not info.comment and info.flag_bits in (0, 0x800))
            require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            require(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG))
            require(not info.is_dir() and 0 < info.file_size <= TEXT_LIMIT)
            require(info.file_size <= max(1024, 200 * info.compress_size))
            with reader.open(info) as stream:
                raw = stream.read(TEXT_LIMIT + 1)
            require(len(raw) == info.file_size)
            entry = zipfile.ZipInfo(info.filename, info.date_time)
            writer.writestr(entry, raw, compress_type=info.compress_type)
            yield index, info.filename, raw
    # No archive comments, opaque attributes, alternate local headers, prefixes or trailers.
    require(rebuilt.getvalue() == data)


class Scan:
    def __init__(self):
        self.issues = []
        self.unknown = []
        self.files = 0
        self.size = 0

    def flag(self, codes, location):
        if codes:
            self.issues.append(dict(location, rules=sorted(codes)))

    def inspect(self, name, data, location, *, allow_zip=True):
        rules = path_rules(name)
        self.flag(rules, location)
        if name.casefold().endswith('.zip'):
            require(allow_zip and len(data) <= TOTAL_LIMIT)
            for number, path, raw in zip_entries(data):
                self.inspect(path, raw, dict(location, member=number), allow_zip=False)
            return
        self.files += 1
        self.size += len(data)
        require(self.files <= ITEM_LIMIT and self.size <= TOTAL_LIMIT)
        if rules:
            return
        try:
            require(0 < len(data) <= TEXT_LIMIT and b'\0' not in data and not data.startswith(b'PK\x03\x04'))
            text = data.decode('utf-8-sig')
            require(text.strip() and not re.search(r'[\x01-\x08\x0b\x0e-\x1f\x7f]', text))
            require(not text.startswith('version https://git-lfs.github.com/spec/'))
            self.flag(classify(text), location)
            if name.casefold().endswith('.json') or text.lstrip().startswith(('{"', '[{')):
                self.flag(json_rules(text), location)
        except (ValueError, RecursionError):
            # An opaque member must not obscure a definite finding in a later member.
            self.unknown.append(location)


class PrivateFile(ValueError):
    def __init__(self, rules):
        super().__init__('PRIVATE_FILE')
        self.rules = rules


def read_file(path):
    supplied = path.absolute()
    # Check both spellings: cwd can hide a private ancestor, and an alias can hide its target.
    if rules := path_rules(supplied.as_posix()):
        raise PrivateFile(rules)
    require('..' not in path.parts)
    supplied_stat = supplied.lstat()
    require(stat.S_ISREG(supplied_stat.st_mode) and supplied_stat.st_nlink == 1)
    path = supplied.resolve(strict=True)
    if path != supplied and (rules := path_rules(path.as_posix())):
        raise PrivateFile(rules)
    before = path.lstat()
    require(os.path.samestat(supplied_stat, before) and before.st_size <= TOTAL_LIMIT)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        require(stat.S_ISREG(opened.st_mode) and opened.st_nlink == 1 and os.path.samestat(before, opened))
        data = stream.read(TOTAL_LIMIT + 1)
    require(len(data) == before.st_size)
    return data


def files(scan, paths):
    require(0 < len(paths) <= ITEM_LIMIT)
    paths = [path.absolute() for path in paths]
    hashes = {}
    scope = hashlib.sha256(b'files\0')
    for number, path in enumerate(paths, 1):
        require(path not in hashes)
        safe_name(path.name)
        location = {'item': number}
        try:
            data = read_file(path)
        except PrivateFile as exc:
            scan.flag(exc.rules, location)
            continue
        label = path.relative_to(Path.cwd()) if path.is_relative_to(Path.cwd()) else path
        scan.inspect(label.as_posix(), data, location)
        hashes[path] = hashlib.sha256(data).digest()
        scope.update(os.fsencode(path) + b'\0' + hashes[path])
    for path, digest in hashes.items():
        try:
            if hashlib.sha256(read_file(path)).digest() != digest:
                raise Stale()
        except PrivateFile as exc:
            scan.flag(exc.rules, {'item': paths.index(path) + 1})
            raise Stale() from exc
        except (OSError, ValueError) as exc:
            raise Stale() from exc
    single = next(iter(hashes.values())).hex() if len(hashes) == 1 else None
    return scope.hexdigest(), single
