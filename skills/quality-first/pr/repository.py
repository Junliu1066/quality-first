"""Local branch facts only. Never check out or execute files under review."""
from pathlib import Path
import re

from delivery_git import _run, git, require_root
from merge import ancestor_of, isolated, simulate, snapshot


def _repository(root):
    root = require_root(root)
    keys = _run(root, 'config', '--name-only', '-z', '--list').lower().split(b'\0')
    if any(key.startswith(b'merge.') and key.endswith(b'.driver') for key in keys):
        raise ValueError('UNSUPPORTED_REPOSITORY')
    if git(root, 'rev-parse', '--is-shallow-repository') != b'false\n':
        raise ValueError('SHALLOW_REPOSITORY')
    algorithm = git(root, 'rev-parse', '--show-object-format').strip()
    if algorithm not in (b'sha1', b'sha256'):
        raise ValueError('UNSUPPORTED_REPOSITORY')
    return root, algorithm.decode('ascii')


def _commit(root, ref, algorithm):
    if not isinstance(ref, str) or not ref.isprintable():
        raise ValueError('INVALID_REF')
    if ref.startswith(('refs/heads/', 'refs/remotes/')):
        git(root, 'check-ref-format', ref)
        oid = _run(root, 'show-ref', '--verify', '--hash', ref).strip().decode('ascii')
    elif ref == 'HEAD':
        oid = git(root, 'rev-parse', '--verify', 'HEAD').strip().decode('ascii')
    else:
        oid = ref.lower()
    if len(oid) != (40 if algorithm == 'sha1' else 64) or not re.fullmatch('[0-9a-f]+', oid):
        raise ValueError('INVALID_REF')
    if git(root, 'cat-file', '-t', oid) != b'commit\n':
        raise ValueError('INVALID_REF')
    return oid


def resolve(root: Path, ref: str) -> str:
    root, algorithm = _repository(root)
    return _commit(root, ref, algorithm)


def _changes(original, current):
    old, old_modes = original
    new, new_modes = current
    content = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    return content | (old_modes ^ new_modes)


def inspect_pair(root: Path, base: str, head: str) -> dict:
    root, algorithm = _repository(root)
    base = _commit(root, base, algorithm)
    head = _commit(root, head, algorithm)
    with isolated(algorithm) as store:
        ancestor = ancestor_of(root, base, head)
        counts = git(root, 'rev-list', '--count', '--left-right', base + '...' + head)
        behind, ahead = map(int, counts.split())
        trees = [git(root, 'rev-parse', oid + '^{tree}').strip() for oid in (ancestor, base, head)]
        original = snapshot(root, trees[0])
        before, base_modes = snapshot(root, trees[1])
        head_files, head_modes = snapshot(root, trees[2])
        tree, conflicts = simulate(root, store, *trees)
        after, merged_modes = snapshot(store, tree) if tree is not None else (None, set())

    return {
        'base': base, 'head': head, 'ancestor': ancestor, 'ahead': ahead, 'behind': behind,
        'sameTree': trees[1] == trees[2], 'tree': tree, 'conflicts': conflicts,
        'before': before, 'headFiles': head_files, 'after': after,
        'ours': _changes(original, (head_files, head_modes)),
        'theirs': _changes(original, (before, base_modes)),
        'executables': {'base': base_modes, 'head': head_modes, 'merged': merged_modes},
        'modeChanges': (base_modes ^ merged_modes) & before.keys() & (after or {}).keys(),
        'findings': [{'code': 'MERGE_CONFLICT', 'level': 'block', 'related': conflicts}]
                    if tree is None else [],
    }
