"""Read local, stationary inputs. File maps are internal evidence, never a report."""
from collections import Counter
from pathlib import Path
import hashlib
import os
import re
import stat
import subprocess
import sys

import contract
import delivery
from delivery_git import git, require_root
import merge
import outbound_files
import repository


_ARTIFACTS = frozenset('node_modules vendor build dist out target generated pods deriveddata '
                       'venv .venv __pycache__ .pytest_cache .mypy_cache .next coverage .gradle'.split())


def _root(path):
    if not isinstance(path, Path) or '..' in path.parts:
        raise ValueError('INVALID_SNAPSHOT')
    path = path.absolute()
    # Darwin's system temporary directories are normally reached via /var or /tmp.
    if sys.platform == 'darwin' and path.parts[1:2] in (('var',), ('tmp',)):
        path = Path('/private', *path.parts[1:])
    if path == path.parent or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError('INVALID_SNAPSHOT')
    if outbound_files.path_rules(path.name) or any(p.casefold() == '.git' for p in path.parts):
        raise ValueError('PRIVATE_TREE')
    if (path / '.git').is_symlink():
        raise ValueError('UNSAFE_WORKTREE')
    return path


def _category(name, aliases):
    contract.relative(name)
    key = outbound_files.safe_name(name)
    if (key.count('/') != name.count('/') or 'git~1' in key.split('/') or
            aliases.setdefault(key, name) != name):
        raise ValueError('UNSAFE_TREE_PATH')
    # node_modules is also in the outbound denylist. Check its descendants
    # independently before allowing a committed tree into merge simulation.
    if outbound_files.path_rules('/'.join(p for p in key.split('/') if p != 'node_modules')):
        return 'private'
    if any(part in _ARTIFACTS for part in key.split('/')) or key.endswith(('.pyc', '.pyo')):
        return 'artifact'
    return None


def _walk(root, excluded):
    pending, aliases = [root], {}
    while pending:
        folder = pending.pop()
        if (folder / '.git').is_symlink() or (folder / '.git').exists():
            raise ValueError('UNSUPPORTED_REPOSITORY')
        for item in folder.iterdir():
            name = item.relative_to(root).as_posix()
            category = _category(name, aliases)
            if len(aliases) > contract.EXPORT_LIMITS['entries']:
                raise ValueError('SNAPSHOT_LIMIT')
            mode = item.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError('UNSAFE_WORKTREE')
            if category:
                excluded[name] = category
            elif stat.S_ISDIR(mode):
                pending.append(item)
            else:
                yield name


def _scope(kind):
    identities = dict.fromkeys(('base', 'head', 'tree', 'ancestor', 'result', 'previewTree'))
    return dict(kind=kind, identities=identities, before=None, after=None, changed=set(),
                targetChanges=set(), topicChanges=set(), topicFiles=None, topicDelta=set(),
                resultOnly=None, conflicts=[], gaps=[], excluded={})


def _inventory(scope, root):
    require_root(root)
    index = git(root, 'ls-files', '--stage', '-v', '-z')
    scope['indexStamp'] = hashlib.sha256(index).hexdigest()
    listing = git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
    aliases, selected = {}, set()
    for name in set(listing.decode().split('\0')[:-1]):
        path = root
        for part in name.split('/'):
            path /= part
            relative = path.relative_to(root).as_posix()
            if not part or part in ('.', '..'):
                raise ValueError('UNSAFE_TREE_PATH')
            category = _category(relative, aliases)
            if len(aliases) > contract.EXPORT_LIMITS['entries']:
                raise ValueError('SNAPSHOT_LIMIT')
            if path.is_symlink():
                raise ValueError('UNSAFE_WORKTREE')
            if category:
                scope['excluded'][relative] = category
                break
            if relative != name and ((path / '.git').is_symlink() or (path / '.git').exists()):
                raise ValueError('UNSUPPORTED_REPOSITORY')
        else:
            selected.add(name)
    current = dict(issues=set())
    delivery.worktree(root, current)
    counts = current['worktree']
    if counts['conflicts']:
        scope['gaps'].append('INDEX_CONFLICT')
    if counts['staged'] and (counts['unstaged'] or counts['untracked']):
        scope['gaps'].append('INDEX_DIFFERS')
    if current['issues'] - {'DIRTY', 'DETACHED'}:
        scope['gaps'].append('INDEX_UNCERTAIN')
    if current.get('head') != '(initial)':
        scope['identities']['head'] = repository.resolve(root, 'HEAD')
    return selected


def _directory(scope, root):
    if (root / '.git').exists():
        names = _inventory(scope, root)
    else:
        names = _walk(root, scope['excluded'])
    return contract.directory(root, names)


def _tree(root, commit):
    tree = git(root, 'rev-parse', commit + '^{tree}').strip().decode('ascii')
    aliases = {}
    for name in merge._entries(root, tree):
        if _category(name, aliases) == 'private':
            raise ValueError('PRIVATE_TREE')
    return tree


def _local(scope, root, before):
    new, modes, digest = _directory(scope, root)
    scope['after'] = new
    scope['identities']['tree'] = digest
    if scope['kind'] == 'worktree':
        stamp = scope['identities']['head']
        if stamp is None:
            raise ValueError('NO_BASELINE')
        old, flags = merge.snapshot(root, _tree(root, stamp))
    elif before is not None:
        # Reading the second export must not replace the current Git index or
        # silently collapse exclusions with the same name on opposite sides.
        previous = _scope('export')
        old, flags, stamp = _directory(previous, before)
        scope['gaps'].extend(previous['gaps'])
        scope['excluded'].update((('before', path), k) for path, k in previous['excluded'].items())
        scope['indexStamp'] = (scope.get('indexStamp'), scope['identities']['head'],
                               previous.get('indexStamp'), previous['identities']['head'])
    else:
        return
    scope['before'] = old
    scope['identities'].update(base=stamp, head=digest)
    scope['changed'] = repository._changes((old, flags), (new, modes))


def _merge(scope, root, base, head, result):
    root, algorithm = repository._repository(root)
    base = repository._commit(root, base, algorithm)
    head = repository._commit(root, 'HEAD' if head is None else head, algorithm)
    if result is not None:
        result = repository._commit(root, result, algorithm)
        parents = git(root, 'rev-list', '--parents', '-1', result).decode('ascii').split()
        if parents != [result, base, head]:
            raise ValueError('RESULT_PARENT_MISMATCH')
    # Pin refs before preflight; inspect_pair reads complete trees into its isolated store.
    ancestor = merge.ancestor_of(root, base, head)
    trees = {commit: _tree(root, commit) for commit in {base, head, ancestor}}
    pair = repository.inspect_pair(root, base, head)
    if pair['ancestor'] != ancestor:
        raise ValueError('GIT_UNVERIFIED')
    flags = pair['executables']
    scope.update(before=pair['before'], topicFiles=pair['headFiles'], conflicts=pair['conflicts'],
                 targetChanges=pair['theirs'], topicChanges=pair['ours'])
    tree = pair['tree']
    preview = pair['after'], flags['merged']
    current = preview
    if result is not None:
        tree = _tree(root, result)
        current = merge.snapshot(root, tree)
        if pair['tree'] is not None:
            scope['resultOnly'] = repository._changes(preview, current)
    scope['identities'].update(base=base, head=head, ancestor=pair['ancestor'],
                               result=result, tree=tree, previewTree=pair['tree'])
    scope['after'] = current[0]
    if tree is not None:
        scope['changed'] = repository._changes((pair['before'], flags['base']), current)
        scope['topicDelta'] = repository._changes((pair['headFiles'], flags['head']), current)
        # A common deletion is absent from *both* parent-to-result diffs.
        if pair['ours'] & pair['theirs']:
            original = merge.snapshot(root, trees[ancestor])
            scope['originalFiles'] = original[0]
            scope['originalDelta'] = repository._changes(original, current)


def _prune(scope):
    # Never turn an excluded committed item into a reported deletion.
    for key in ('before', 'after', 'topicFiles', 'changed', 'topicDelta', 'resultOnly', 'originalFiles', 'originalDelta',
                'targetChanges', 'topicChanges', 'conflicts'):
        values = scope.get(key)
        if not values:
            continue
        aliases = {}
        for name in list(values):
            category = _category(name, aliases)
            if category == 'private':
                raise ValueError('PRIVATE_TREE')
            if category:
                parts = name.split('/')
                stop = next((i for i, part in enumerate(parts, 1)
                             if outbound_files.safe_name(part) in _ARTIFACTS), len(parts))
                scope['excluded']['/'.join(parts[:stop])] = category
                if isinstance(values, dict):
                    del values[name]
                else:
                    values.remove(name)


def _select(mode, before, worktree, base, head, result):
    if type(worktree) is not bool:
        raise ValueError('INVALID_SCOPE')
    choices = sum((before is not None, worktree, base is not None))
    if mode == 'checkup' and not choices and head is result is None:
        return 'project'
    if mode != 'daily' or choices != 1:
        raise ValueError('INVALID_SCOPE')
    if base is not None:
        if result is not None and head is None:
            raise ValueError('INVALID_SCOPE')
        return 'preview' if result is None else 'result'
    if head is not None or result is not None:
        raise ValueError('INVALID_SCOPE')
    return 'worktree' if worktree else 'export'


def capture(root: Path, mode: str, *, before=None, worktree=False, base=None, head=None, result=None) -> dict:
    scope = _scope(_select(mode, before, worktree, base, head, result))
    try:
        root = _root(root)
        if before is not None:
            before = _root(before)
            if (before.samefile(root) or any(before.samefile(p) for p in root.parents)
                    or any(root.samefile(p) for p in before.parents)):
                raise ValueError('INVALID_SNAPSHOT')
        scope['rootStamp'] = hashlib.sha256(b'\0'.join(os.fsencode(path) for path in (root, before)
                                                     if path is not None)).hexdigest()
        if base is not None:
            _merge(scope, root, base, head, result)
        else:
            _local(scope, root, before)
        if base is not None or worktree:
            _prune(scope)
        scope['excluded'] = dict(Counter(scope['excluded'].values()))
        scope['gaps'].extend(key.upper() + '_EXCLUDED' for key in sorted(scope['excluded']))
        return scope
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        if isinstance(exc, ValueError) and re.fullmatch('[A-Z][A-Z_]+', str(exc)):
            raise
        raise ValueError('INVALID_SNAPSHOT') from None


def fresh(snapshot, root, mode, **kwargs) -> bool:
    try:
        return snapshot == capture(root, mode, **kwargs)
    except ValueError:
        return False
