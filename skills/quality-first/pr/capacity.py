"""Read-only preflight for stationary, controlled exports. No review authority."""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import sys
import warnings

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'scripts')]
import contract  # noqa: E402
import scope08  # noqa: E402
from boundary import require  # noqa: E402


LIMITS = contract.EXPORT_LIMITS
SCAN_LIMIT = 24000
LANGUAGES = {'.py': 'python', '.go': 'go', '.js': 'javascript', '.jsx': 'javascript',
             '.mjs': 'javascript', '.cjs': 'javascript', '.ts': 'typescript',
             '.tsx': 'typescript', '.sql': 'sql', '.java': 'java', '.kt': 'kotlin',
             '.rs': 'rust', '.swift': 'swift', '.rb': 'ruby', '.sh': 'shell',
             '.c': 'c', '.cpp': 'cpp', '.cs': 'csharp'}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('INVALID_EXPORT')


@contextmanager
def directory(parts, parent=None):
    # Open each component relative to its pinned parent, including the input prefix.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(parts[0], flags, dir_fd=parent)
    try:
        for part in parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def scan(root):
    entries = {}
    device = os.fstat(root).st_dev

    def walk(fd, prefix):
        with os.scandir(fd) as stream:
            for item in stream:
                if len(entries) >= SCAN_LIMIT:
                    raise ValueError('SCAN_LIMIT')
                name = prefix + item.name
                contract.relative(name)
                info = os.stat(item.name, dir_fd=fd, follow_symlinks=False)
                require(info.st_dev == device and name not in entries)
                entries[name] = info
                if stat.S_ISDIR(info.st_mode):
                    with directory([item.name], fd) as child:
                        require(os.path.samestat(info, os.fstat(child)))
                        walk(child, name + '/')
                else:
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    walk(root, '')
    return entries


def summary(entries):
    sizes = [s.st_size for s in entries.values() if stat.S_ISREG(s.st_mode)]
    languages = Counter(LANGUAGES.get(Path(name).suffix.lower(), 'unknown')
                        for name, s in entries.items() if stat.S_ISREG(s.st_mode))
    counts = dict(files=len(sizes), directories=len(entries) - len(sizes), entries=len(entries),
                  bytes=sum(sizes), largestBytes=max(sizes, default=0), languages=languages)
    counts['exceeded'] = [key for key, limit in LIMITS.items() if counts[key] > limit]
    return counts


def batches(entries):
    # Each range includes its ancestor directories, even when already assigned earlier.
    rows = []
    first = 1
    files = size = 0
    included = set()
    for index, name in enumerate(sorted(entries), 1):
        info = entries[name]
        regular = stat.S_ISREG(info.st_mode)
        length = info.st_size if regular else 0
        if length > LIMITS['largestBytes']:
            return []
        needed = {name} | {name[:i] for i, char in enumerate(name) if char == '/'}
        if (files + regular > LIMITS['files'] or size + length > LIMITS['bytes']
                or len(included) + len(needed - included) > LIMITS['entries']):
            rows.append(dict(first=first, last=index - 1, entries=len(included), files=files, bytes=size))
            first = index
            included.clear()
            files = size = 0
        included.update(needed)
        files += regular
        size += length
    if included:
        rows.append(dict(first=first, last=len(entries), entries=len(included), files=files, bytes=size))
    return rows


def contents(root, entries):
    data, executable = {}, set()
    for name, info in entries.items():
        if not stat.S_ISREG(info.st_mode):
            continue
        *parts, leaf = name.split('/')
        with directory(parts or ['.'], root) as folder:
            fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, 'rb') as stream:
                current = os.fstat(fd)
                require(os.path.samestat(info, current) and current.st_nlink == 1)
                data[name] = stream.read(info.st_size + 1)
                require(len(data[name]) == info.st_size)
        if info.st_mode & stat.S_IXUSR:
            executable.add(name)
    return data, executable


def inventory(result, root, old, sites):
    current = scan(root)
    previous = scan(old) if old is not None else {}
    if old is not None:
        # Textual prefix checks miss case and Unicode aliases on some filesystems.
        for fd, other in ((root, previous), (old, current)):
            identity = os.fstat(fd)
            require(not any(os.path.samestat(identity, item) for item in other.values()))
    result['export'] = summary(current)
    result['batches'] = batches(current)
    trees = [result['export']]
    if old is not None:
        result['before'] = summary(previous)
        result['beforeBatches'] = batches(previous)
        trees.append(result['before'])
    gaps = result['gaps']
    if any('unknown' in tree['languages'] for tree in trees):
        gaps.append('UNKNOWN_LANGUAGE')
    if any(tree['exceeded'] for tree in trees):
        gaps.extend(['SNAPSHOT_LIMIT', 'BATCHES_UNVERIFIED', 'CROSS_BATCH_DEPENDENCIES_UNVERIFIED'])
        return
    if not sites:
        return
    before, left = contents(old, previous)
    after, right = contents(root, current)
    # Only count the existing reviewer's sites. Never emit names, code, IDs or warnings.
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        rows = scope08.inventory(dict(before=before, after=after, base='old', tree='new',
                                      modeChanges=left ^ right))
    result['sites'] = len(rows)
    result['unresolved'] = sum(row['unresolved'] for row in rows)
    if result['unresolved']:
        gaps.append('UNRESOLVED_SITES')


def export_path(value):
    path = Path(value)
    require(value and '..' not in path.parts)
    path = path.absolute()
    require(path.anchor == '/' and path.parent != path)
    return path


def main():
    result = dict(authorized=False, complete=False, executed=False, gaps=[], sites=None,
                  limits=dict(LIMITS, sites=scope08.MAX_SITES, scanEntries=SCAN_LIMIT))
    parser = Parser(description='只读清点静止导出目录，不执行项目、不授权。', allow_abbrev=False)
    parser.add_argument('root')
    parser.add_argument('--before')
    parser.add_argument('--sites', action='store_true', help='仅两树容量允许时读取内容清点变更位置')
    parser.add_argument('--json', action='store_true', help='默认即为 JSON')
    try:
        args = parser.parse_args()
        path = export_path(args.root)
        require(not args.sites or args.before is not None)
        with directory(path.parts) as root:
            if args.before is None:
                inventory(result, root, None, False)
            else:
                before = export_path(args.before)
                require(not path.is_relative_to(before) and not before.is_relative_to(path))
                with directory(before.parts) as old:
                    require(not os.path.samestat(os.fstat(root), os.fstat(old)))
                    inventory(result, root, old, args.sites)
    except (ValueError, TypeError, OSError, RecursionError, OverflowError, NotImplementedError) as error:
        gap = str(error) if str(error) in ('SCAN_LIMIT', 'SCOPE_LIMIT') else 'INVALID_EXPORT'
        result['gaps'].append(gap)
        result['batches'] = []
        if 'beforeBatches' in result:
            result['beforeBatches'] = []
    result['status'] = 'UNVERIFIED' if result['gaps'] else 'INVENTORY_ONLY'
    print(json.dumps(result, sort_keys=True))
    return 2 if result['gaps'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
