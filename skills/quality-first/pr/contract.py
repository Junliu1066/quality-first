"""Read an optional reviewer-owned change contract, never a candidate command."""
from fnmatch import fnmatchcase
import hashlib
import os
import re
import stat

from boundary import load, require
from privacy import classify


EXPORT_LIMITS = dict(files=4000, entries=6000, bytes=32 * 1024**2, largestBytes=2 * 1024**2)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r'[\w][\w.:-]{0,95}', value) and not classify(value))


def relative(value):
    require(isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable())
    require('\\' not in value and ':' not in value and '\x00' not in value)
    require(all(part.casefold() not in ('', '.', '..', '.git') for part in value.split('/')))


def patterns(items):
    require(isinstance(items, list) and 1 <= len(items) <= 128)
    for value in items:
        relative(value)
        require('[' not in value and ']' not in value)
    require(len(set(items)) == len(items))


def checks(spec):
    require(isinstance(spec, dict) and {'runner', 'required'} <= spec.keys()
            and spec.keys() <= {'runner', 'required', 'baseExtra', 'headExtra', 'mergedExtra'})
    require(spec['runner'] in ('python', 'node', 'go'))
    require(all(isinstance(items, list) and items for key, items in spec.items() if key != 'runner'))
    required = [name for key, items in spec.items() if key != 'runner' for name in items]
    require(1 <= len(required) <= 2048)
    for name in required:
        require(isinstance(name, str) and re.fullmatch(r'[\w][\w. :/-]{0,199}', name))
        require(name.strip() == name and not classify(name))
    require(len(set(required)) == len(required))


def validate(data):
    defaults = dict(modules={}, forbid=[], writers={}, protected=[], cases='cases.txt', owners={})
    require(isinstance(data, dict) and type(data.get('schema')) is int and data['schema'] == 1)
    require(data.keys() <= defaults.keys() | {'schema', 'scope', 'intent', 'checks', 'contracts'})
    if 'intent' in data:
        identifier(data['intent'])
    if 'scope' in data:
        patterns(data['scope'])
    if 'protected' in data:
        patterns(data['protected'])
    if 'checks' in data:
        checks(data['checks'])
    policy = defaults | data
    policy['requireManifest'] = 'cases' in data
    relative(policy['cases'])
    require(not set('*?[]') & set(policy['cases']))
    for key in ('modules', 'writers', 'owners'):
        require(isinstance(policy[key], dict) and len(policy[key]) <= 256)
    modules = policy['modules']
    for key, paths in modules.items():
        identifier(key)
        patterns(paths)
    require(sum(map(len, modules.values())) <= 512)
    for field, owner in policy['writers'].items():
        identifier(field)
        require(field.isidentifier() and owner in modules)
    for module, owner in policy['owners'].items():
        require(module in modules)
        identifier(owner)
    require(isinstance(policy['forbid'], list) and len(policy['forbid']) <= 512)
    for pair in policy['forbid']:
        require(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1])
        require(all(name in modules for name in pair))
    # A declared contract connects paths even when no language-specific parser is available.
    groups = policy.get('contracts', {})
    require(isinstance(groups, dict) and len(groups) <= 128)
    for name, group in groups.items():
        identifier(name)
        require(isinstance(group, dict) and set(group) == {'providers', 'consumers'})
        patterns(group['providers'])
        patterns(group['consumers'])
    require(sum(len(items) for group in groups.values() for items in group.values()) <= 512)
    return policy


def read_policy(path, roots):
    if path is None:
        return validate({'schema': 1}), None
    try:
        source = path.resolve(strict=True)
        require(all(not source.is_relative_to(root) for root in roots))
        require(not path.is_symlink() and source.is_file() and source.stat().st_nlink == 1)
        data, digest = load(source)
        return validate(data), digest
    except (OSError, TypeError, ValueError, RuntimeError, OverflowError) as exc:
        raise ValueError('INVALID_POLICY') from exc


def matches(path, globs):
    return any(fnmatchcase(path, rule) for rule in globs)


def _walk(root):
    entries = [root]
    count = 0
    while entries:
        folder = entries.pop()
        for item in folder.iterdir():
            count += 1
            name = item.relative_to(root).as_posix()
            relative(name)
            info = item.lstat()
            if count > EXPORT_LIMITS['entries']:
                raise ValueError('SNAPSHOT_LIMIT')
            if stat.S_ISDIR(info.st_mode):
                entries.append(item)
                continue
            yield name


def directory(root, selected=None):
    """Read a bounded export or an explicit non-ignored worktree inventory."""
    if not root.is_dir() or root == root.parent:
        raise ValueError('INVALID_SNAPSHOT')
    files, executable, size = {}, set(), 0
    digest = hashlib.sha256()
    for name in _walk(root) if selected is None else selected:
        relative(name)
        item = root / name
        if item.resolve() != item:
            raise ValueError('UNSAFE_WORKTREE')
        try:
            info = item.lstat()
        except FileNotFoundError:
            if selected is not None:
                continue
            raise
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('UNSAFE_WORKTREE')
        size += info.st_size
        if (info.st_size > EXPORT_LIMITS['largestBytes'] or size > EXPORT_LIMITS['bytes']
                or len(files) >= EXPORT_LIMITS['files']):
            raise ValueError('SNAPSHOT_LIMIT')
        with os.fdopen(os.open(item, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            require(os.path.samestat(os.fstat(stream.fileno()), info))
            files[name] = stream.read(info.st_size + 1)
            require(len(files[name]) == info.st_size)
        if info.st_mode & stat.S_IXUSR:
            executable.add(name)
    for name in sorted(files):
        digest.update(name.encode() + b'\0' + bytes([name in executable]) + hashlib.sha256(files[name]).digest())
    return files, executable, digest.hexdigest()


def exports(before, after):
    require(not before.is_relative_to(after) and not after.is_relative_to(before))
    old, old_modes, first = directory(before)
    new, modes, last = directory(after)
    return dict(base=first, head=last, tree=last, sameTree=first == last, before=old, after=new,
                conflicts=[], findings=[], modeChanges=old_modes ^ modes,
                executables={'base': old_modes, 'merged': modes})
