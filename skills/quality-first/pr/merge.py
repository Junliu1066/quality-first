"""Read committed trees and simulate a merge in a disposable, bare object store."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata

from delivery_git import _COMMAND, _ENV


FILE_LIMIT = 2 * 1024 * 1024
TREE_LIMIT = 32 * 1024 * 1024
COUNT_LIMIT = 4000


def _run(store, *args, data=b'', allow_one=False):
    # Keep potentially large tree listings out of memory until bounded.
    with tempfile.TemporaryFile(dir='/tmp') as output:
        result = subprocess.run([*_COMMAND, *args], cwd=store, env=_ENV, input=data,
                                stdout=output, stderr=subprocess.PIPE, timeout=30)
        if result.returncode == 129 and args[0] == 'merge-tree':
            raise ValueError('GIT_TOO_OLD')
        if result.stderr or result.returncode not in ((0, 1) if allow_one else (0,)):
            raise ValueError('GIT_UNVERIFIED')
        if output.tell() > TREE_LIMIT + COUNT_LIMIT * 128:
            raise ValueError('TREE_LIMIT')
        output.seek(0)
        return result.returncode, output.read()


@contextmanager
def isolated(algorithm):
    try:
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            store = Path(folder)
            _run(store, 'init', '--bare', '--quiet', '--template=', '--object-format=' + algorithm)
            yield store
    except (OSError, subprocess.SubprocessError, RuntimeError):
        raise ValueError('GIT_UNVERIFIED') from None


def ancestor_of(store, base, head):
    status, output = _run(store, 'merge-base', '--all', base, head, allow_one=True)
    if status == 1:
        raise ValueError('NO_COMMON_ANCESTOR')
    ancestors = output.splitlines()
    if len(ancestors) != 1:
        raise ValueError('AMBIGUOUS_ANCESTOR')
    return ancestors[0].decode('ascii')


def _path(raw):
    try:
        path = raw.decode('utf-8')
    except UnicodeError:
        raise ValueError('UNSAFE_TREE_PATH') from None
    if not path.isprintable() or '\\' in path or ':' in path:
        raise ValueError('UNSAFE_TREE_PATH')
    for component in path.split('/'):
        if component.casefold().rstrip(' .') in ('', '.git', 'git~1'):
            raise ValueError('UNSAFE_TREE_PATH')
    return path


def _entries(store, tree):
    # Include directory entries: a file `Dir` can collide with the parent of `dir/file`.
    _, listing = _run(store, 'ls-tree', '-rtlz', tree)
    entries = {}
    seen = set()
    total = 0
    for row in listing.split(b'\0')[:-1]:
        metadata, _, raw = row.partition(b'\t')
        mode, kind, oid, size = metadata.split()
        path = _path(raw)
        canonical = unicodedata.normalize('NFC', path).casefold()
        if canonical in seen:
            raise ValueError('UNSAFE_TREE_PATH')
        seen.add(canonical)
        if mode == b'040000' and kind == b'tree':
            continue
        if mode not in (b'100644', b'100755') or kind != b'blob':
            raise ValueError('UNSUPPORTED_TREE_ENTRY')
        if not size.isdigit():
            raise ValueError('GIT_UNVERIFIED')
        total += int(size)
        if len(entries) >= COUNT_LIMIT or int(size) > FILE_LIMIT or total > TREE_LIMIT:
            raise ValueError('TREE_LIMIT')
        entries[path] = (mode, oid, int(size))
    return entries


def snapshot(store, tree):
    entries = _entries(store, tree)
    request = b''.join(oid + b'\n' for _, oid, _ in entries.values())
    _, output = _run(store, 'cat-file', '--batch', data=request)
    stream = BytesIO(output)
    files, executables = {}, set()
    for path, (mode, oid, size) in entries.items():
        if stream.readline() != oid + b' blob %d\n' % size:
            raise ValueError('GIT_UNVERIFIED')
        files[path] = stream.read(size)
        if stream.read(1) != b'\n':
            raise ValueError('GIT_UNVERIFIED')
        if mode == b'100755':
            executables.add(path)
    return files, executables


def _copy_tree(root, store, tree, parent=None):
    # Alternates are not read-only: Git freshens existing loose objects on write.
    # Copy only the bounded tree closure, never history or source configuration.
    with tempfile.TemporaryFile(dir=store) as pack:
        result = subprocess.run([*_COMMAND, 'pack-objects', '--stdout', '--revs', '--no-progress'],
                                cwd=root, env=_ENV, input=tree + b'\n', stdout=pack,
                                stderr=subprocess.PIPE, timeout=30)
        if result.returncode or result.stderr:
            raise ValueError('GIT_UNVERIFIED')
        pack.seek(0)
        result = subprocess.run([*_COMMAND, 'index-pack', '--stdin'], cwd=store, env=_ENV,
                                stdin=pack, capture_output=True, timeout=30)
        if result.returncode or result.stderr:
            raise ValueError('GIT_UNVERIFIED')
    identity = b'PR <> 1000000000 +0000\n'
    data = b'tree ' + tree + b'\n'
    if parent:
        data += b'parent ' + parent + b'\n'
    data += b'author ' + identity + b'committer ' + identity + b'\npreview\n'
    return _run(store, 'hash-object', '-w', '-t', 'commit', '--stdin', data=data)[1].strip()


def simulate(root, store, ancestor, base, head):
    # There is exactly one merge base. No other history is needed for three-way merge.
    parent = _copy_tree(root, store, ancestor)
    left = _copy_tree(root, store, base, parent)
    right = _copy_tree(root, store, head, parent)
    status, output = _run(store, 'merge-tree', '--write-tree', '--name-only',
                          '--no-messages', '-z', left, right, allow_one=True)
    tree, _, rest = output.partition(b'\0')
    if status == 1:
        # Directory-level conflicts need not list any unmerged files.
        return None, sorted({_path(path) for path in rest.split(b'\0') if path})
    if rest or not output.endswith(b'\0') or not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', tree):
        raise ValueError('MERGE_UNVERIFIED')
    return tree.decode('ascii'), []
