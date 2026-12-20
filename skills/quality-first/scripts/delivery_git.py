"""Local Git plumbing for trusted, stationary snapshots and fixed internal argv only."""
import os
from pathlib import Path
import subprocess


_ENV = {
    'PATH': '/usr/bin:/bin', 'HOME': os.devnull, 'LC_ALL': 'C',
    'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
    'GIT_ATTR_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': '',
    'GIT_NO_LAZY_FETCH': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_OPTIONAL_LOCKS': '0',
}
_COMMAND = ['/usr/bin/git', '--no-pager', '-c', 'core.hooksPath=' + os.devnull,
            '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
            '-c', 'credential.helper=', '-c', 'protocol.allow=never',
            '-c', 'core.excludesFile=' + os.devnull, '-c', 'core.attributesFile=' + os.devnull]
_READ = {'rev-parse', 'ls-files', 'diff-index', 'cat-file', 'ls-tree', 'rev-list',
         'diff-tree', 'merge-base', 'check-ref-format', 'for-each-ref', 'status'}


def _run(root, *args):
    try:
        result = subprocess.run([*_COMMAND, *args], cwd=root, env=_ENV, timeout=30,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=True)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError('GIT_UNVERIFIED') from None
    # Git can omit a broken ref with a warning and still return success.
    if result.stderr:
        raise ValueError('GIT_UNVERIFIED')
    return result.stdout


def git(root: Path, *args: str) -> bytes:
    """Call after require_root. Never pass through unvalidated user options."""
    if not args or args[0] not in _READ or (args[0] == 'diff-index' and '--cached' not in args):
        raise ValueError('UNSUPPORTED_QUERY')
    if args[0] in ('diff-index', 'diff-tree'):
        args = (args[0], '--no-ext-diff', '--no-textconv', *args[1:])
    return _run(root, *args)


def require_root(root: Path) -> Path:
    try:
        root = root.resolve(strict=True)
        if not (root / '.git').exists() or git(root, 'rev-parse', '--show-toplevel') != os.fsencode(root) + b'\n':
            raise ValueError('NOT_ROOT')
        # Reject promisor stores even on Git versions predating GIT_NO_LAZY_FETCH.
        # Status may also invoke a clean filter when stat metadata differs.
        keys = _run(root, 'config', '--name-only', '-z', '--list').lower().split(b'\0')
        if any(key.startswith(b'filter.') or key == b'extensions.partialclone' or
               key.endswith((b'.promisor', b'.partialclonefilter')) for key in keys):
            raise ValueError('UNSUPPORTED_REPOSITORY')
        common = git(root, 'rev-parse', '--git-common-dir').removesuffix(b'\n')
        if (root / os.fsdecode(common) / 'info/grafts').exists():
            raise ValueError('UNSUPPORTED_HISTORY')
    except (OSError, RuntimeError):
        raise ValueError('GIT_UNVERIFIED') from None
    return root
