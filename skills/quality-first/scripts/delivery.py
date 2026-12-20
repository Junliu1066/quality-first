"""Check local ancestry and suggest a stable version. Never synchronize or publish."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery_git import git, require_root  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('INVALID_ARGUMENTS')


def options():
    parser = Parser(description=__doc__, allow_abbrev=False, add_help=False)
    parser.add_argument('root')
    parser.add_argument('--base', required=True, action='append')
    parser.add_argument('--required', action='append', default=[])
    parser.add_argument('--observed-base', action='append')
    parser.add_argument('--current', action='append')
    parser.add_argument('--change', action='append', choices=('none', 'fix', 'feature', 'breaking'))
    args = parser.parse_args()
    for key in ('base', 'observed_base', 'current', 'change'):
        values = getattr(args, key)
        if values:
            if len(values) != 1 or not values[0]:
                raise ValueError('INVALID_ARGUMENTS')
            setattr(args, key, values[0])
    if not args.root or bool(args.current) != bool(args.change):
        raise ValueError('INVALID_ARGUMENTS')
    return args


def version_advice(root, current, change, result):
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', current):
        raise ValueError('INVALID_VERSION')
    major, minor, patch = map(int, current.split('.'))
    version = {'none': current, 'fix': f'{major}.{minor}.{patch + 1}',
               'feature': f'{major}.{minor + 1}.0', 'breaking': f'{major + 1}.0.0'}[change]
    result['suggestedVersion'] = version
    if change == 'none':
        return
    names = {version.encode(), b'v' + version.encode()}
    refs = git(root, 'for-each-ref', '--format=%(refname)', 'refs/tags', 'refs/heads', 'refs/remotes')
    for ref in refs.splitlines():
        if ref.startswith(b'refs/tags/') and ref.removeprefix(b'refs/tags/') in names:
            result['issues'].add('TAG_EXISTS')
        elif ref.split(b'/', 2)[-1].split(b'/', 1)[0] in names or ref.rsplit(b'/', 1)[-1] in names:
            result['issues'].add('NAME_COLLISION')


def worktree(root, result):
    issues = result['issues']
    flags = git(root, 'ls-files', '-v', '-z').split(b'\0')
    if any(row and (row[:1].islower() or row.startswith(b'S ')) for row in flags):
        issues.add('INDEX_UNCERTAIN')
    counts = dict(staged=0, unstaged=0, untracked=0, conflicts=0)
    rows = git(root, 'status', '--porcelain=v2', '-z', '--branch', '--no-ahead-behind',
               '--no-renames', '--untracked-files=all', '--ignore-submodules=all')
    for row in rows.split(b'\0'):
        if row.startswith(b'# branch.head '):
            result['branch'] = 'DETACHED' if row == b'# branch.head (detached)' else 'ATTACHED'
        elif row.startswith(b'# branch.oid '):
            result['head'] = row.split()[-1].decode('ascii')
        elif row.startswith(b'1 '):
            counts['staged'] += row[2:3] != b'.'
            counts['unstaged'] += row[3:4] != b'.'
        elif row.startswith(b'u '):
            counts['conflicts'] += 1
        elif row.startswith(b'? '):
            counts['untracked'] += 1
        elif row and not row.startswith(b'# '):
            raise ValueError('UNKNOWN_STATUS')
    if any(counts.values()):
        issues.add('DIRTY')
    if result.get('branch') != 'ATTACHED':
        issues.add('DETACHED')
    if any(row.startswith(b'160000 ') for row in git(root, 'ls-files', '-s', '-z').split(b'\0')):
        issues.add('SUBMODULE_UNVERIFIED')
    result['worktree'] = counts


def compare(root, args, result):
    issues = result['issues']
    if not re.fullmatch(r'refs/(?:heads/.+|remotes/[^/]+/.+)', args.base):
        raise ValueError('INVALID_REF')
    git(root, 'check-ref-format', args.base)
    refs = git(root, 'for-each-ref', '--format=%(refname) %(objectname) %(objecttype) %(symref)', args.base)
    matches = [row.split() for row in refs.splitlines() if row.startswith(args.base.encode() + b' ')]
    if len(matches) != 1 or len(matches[0]) != 3 or matches[0][2] != b'commit':
        issues.add('BASE_UNVERIFIED')
        return
    base = result['base'] = matches[0][1].decode('ascii')
    head = result.get('head', '')
    if not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', base):
        raise ValueError('INVALID_OBJECT')
    for oid in [head, *args.required, *([args.observed_base] if args.observed_base else [])]:
        if not re.fullmatch(f'[0-9a-fA-F]{{{len(base)}}}', oid):
            raise ValueError('INVALID_OBJECT')
    if not args.observed_base:
        issues.add('CACHE_ONLY')
    elif args.observed_base.lower() != base:
        issues.add('BASE_CHANGED')
    if git(root, 'rev-parse', '--is-shallow-repository') != b'false\n':
        issues.add('SHALLOW')
        return
    counts = git(root, 'rev-list', '--left-right', '--count', head + '...' + base, '--')
    ahead, behind = map(int, counts.split())
    result.update(ahead=ahead, behind=behind)
    if behind:
        issues.add('DIVERGED' if ahead else 'BEHIND')
    for sha in args.required:
        try:
            if git(root, 'cat-file', '-t', sha) != b'commit\n':
                raise ValueError('NOT_COMMIT')
            missing = int(git(root, 'rev-list', '--count', '--max-count=1', head + '..' + sha, '--'))
        except ValueError:
            result['required'].append('UNKNOWN')
            issues.add('REQUIRED_UNKNOWN')
            continue
        result['required'].append('NOT_ANCESTOR' if missing else 'ANCESTOR')
        if missing:
            issues.add('REQUIRED_MISSING')


def main():
    issues = set()
    result = dict(authorized=False, remoteVerified=False, rootVerified=False, required=[], issues=issues)
    try:
        args = options()
        root = require_root(Path(args.root))
        result['rootVerified'] = True
        worktree(root, result)
        compare(root, args, result)
        if args.current:
            version_advice(root, args.current, args.change, result)
    except (ValueError, OSError):
        issues.add('INPUT_OR_REPOSITORY_UNVERIFIED')
    if issues & {'DIRTY', 'BEHIND', 'DIVERGED', 'REQUIRED_MISSING', 'TAG_EXISTS', 'NAME_COLLISION'}:
        code = 1
    elif 'BASE_CHANGED' in issues:
        code = 3
    else:
        code = 2 if issues else 0
    result['status'] = ['LOCAL_CHECKED', 'BLOCK', 'UNVERIFIED', 'STALE'][code]
    result['issues'] = sorted(issues)
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == '__main__':
    sys.exit(main())
