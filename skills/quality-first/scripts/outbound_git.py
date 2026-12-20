"""Inspect Git objects, not whatever is currently in the filesystem."""
import hashlib
import os
import re

from boundary import require
from delivery_git import git, require_root
from outbound_files import ITEM_LIMIT, Stale, TEXT_LIMIT, TOTAL_LIMIT, safe_name


def current(root):
    return git(root, 'rev-parse', '--verify', 'HEAD').strip().decode('ascii')


def object_bytes(root, kind, oid, limit):
    require(git(root, 'cat-file', '-t', oid).strip() == kind.encode())
    size = int(git(root, 'cat-file', '-s', oid))
    require(0 <= size <= limit)
    data = git(root, 'cat-file', kind, oid)
    require(len(data) == size)
    return data


def changed(scan, root, data, **where):
    # --raw -z --no-renames: metadata and path are separate NUL-terminated fields.
    parts = data.split(b'\0')
    require(parts.pop() == b'' and len(parts) % 2 == 0 and len(parts) <= 2 * ITEM_LIMIT)
    for index in range(0, len(parts), 2):
        old_mode, mode, _, oid, action = parts[index].decode('ascii').split()
        require(old_mode.startswith(':') and action in {'A', 'M', 'D', 'T'})
        if action == 'D':
            continue
        require(mode in ('100644', '100755') and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', oid))
        name = parts[index + 1].decode('utf-8')
        safe_name(name)
        limit = TOTAL_LIMIT if name.casefold().endswith('.zip') else TEXT_LIMIT
        scan.inspect(name, object_bytes(root, 'blob', oid, limit), dict(where, item=index // 2 + 1))


DIFF = ('--raw', '--no-abbrev', '--no-renames', '--ignore-submodules=none', '-r', '-z')


def index(scan, path):
    root = require_root(path)
    require(not git(root, 'ls-files', '-u', '-z'))
    # An unborn branch has no HEAD; compare its index directly with an empty tree.
    refs = git(root, 'rev-parse', '--revs-only', 'HEAD').strip()
    if refs:
        args = ('diff-index', '--cached', *DIFF, 'HEAD', '--')
        raw = git(root, *args)
        changed(scan, root, raw)
    else:
        args = ('ls-files', '--stage', '-z')
        raw = git(root, *args)
        require(raw.endswith(b'\0') and raw.count(b'\0') <= ITEM_LIMIT)
        for i, row in enumerate(raw[:-1].split(b'\0'), 1):
            meta, name = row.split(b'\t', 1)
            mode, oid, stage = meta.decode('ascii').split()
            require(mode in ('100644', '100755') and stage == '0')
            path = name.decode('utf-8')
            safe_name(path)
            scan.inspect(path, object_bytes(root, 'blob', oid, TOTAL_LIMIT), {'item': i})
    require(scan.files)
    if refs != git(root, 'rev-parse', '--revs-only', 'HEAD').strip() or raw != git(root, *args):
        raise Stale()
    return hashlib.sha256(b'index\0' + os.fsencode(root) + b'\0' + refs + b'\0' + raw).hexdigest()


def history(scan, path, base, head, report):
    root = require_root(path)
    require(git(root, 'rev-parse', '--is-shallow-repository') == b'false\n')
    require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', head))
    if current(root) != head:
        raise Stale()
    require(git(root, 'cat-file', '-t', head) == b'commit\n')
    revisions = head
    if base is not None:
        require(len(base) == len(head) and re.fullmatch('[0-9a-f]+', base))
        require(git(root, 'cat-file', '-t', base) == b'commit\n')
        git(root, 'merge-base', '--is-ancestor', base, head)
        revisions = base + '..' + head
    commits = git(root, 'rev-list', '--reverse', '--topo-order', '--max-count=129', revisions, '--').splitlines()
    require(0 < len(commits) <= 128 and commits[-1].decode() == head)
    report['commits'] = len(commits)
    for number, value in enumerate(commits, 1):
        oid = value.decode('ascii')
        raw = object_bytes(root, 'commit', oid, TEXT_LIMIT)
        scan.inspect('commit.txt', raw, {'commit': number, 'metadata': True}, allow_zip=False)
        parents = [line[7:].decode('ascii') for line in raw.partition(b'\n\n')[0].splitlines()
                   if line.startswith(b'parent ')]
        require(all(re.fullmatch(f'[0-9a-f]{{{len(head)}}}', parent) for parent in parents))
        # All side parents are themselves visited. Compare the merge result against its first parent.
        start = (parents[0],) if parents else ('--root',)
        delta = git(root, 'diff-tree', '--no-commit-id', *DIFF, *start, oid, '--')
        changed(scan, root, delta, commit=number)
    if current(root) != head:
        raise Stale()
    return hashlib.sha256(b'history\0' + os.fsencode(root) + b'\0' + revisions.encode()).hexdigest()
