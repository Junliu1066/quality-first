"""Local preflight for a specific outgoing payload. No network, Git writes or approvals."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import require  # noqa: E402
from outbound_files import Scan, Stale, files  # noqa: E402
from outbound_git import history, index  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse diagnostics can otherwise echo a secret supplied in place of a path.
        raise ValueError('INVALID_ARGUMENTS')


def options():
    parser = Parser(description=__doc__, allow_abbrev=False, add_help=False)
    modes = parser.add_subparsers(dest='mode', required=True)
    payload = modes.add_parser('files', allow_abbrev=False, add_help=False)
    payload.add_argument('paths', nargs='+', type=Path)
    staged = modes.add_parser('index', allow_abbrev=False, add_help=False)
    staged.add_argument('root', type=Path)
    commits = modes.add_parser('history', allow_abbrev=False, add_help=False)
    commits.add_argument('root', type=Path)
    group = commits.add_mutually_exclusive_group(required=True)
    group.add_argument('--base', action='append')
    group.add_argument('--all-ancestors', action='store_true')
    commits.add_argument('--head', required=True, action='append')
    for cmd in (payload, staged, commits):
        cmd.add_argument('--expect', action='append')
    args = parser.parse_args()
    for name in ('expect', 'base', 'head'):
        values = getattr(args, name, None)
        if values:
            require(len(values) == 1 and values[0])
            setattr(args, name, values[0])
    require(not args.expect or re.fullmatch('[0-9a-f]{64}', args.expect))
    return args


def main():
    scan = Scan()
    result = dict(authorized=False, issues=scan.issues)
    single = None
    try:
        args = options()
        result['scope'] = args.mode
        if args.mode == 'files':
            stamp, single = files(scan, args.paths)
        elif args.mode == 'index':
            stamp = index(scan, args.root)
        else:
            stamp = history(scan, args.root, args.base, args.head, result)
        if args.expect and args.expect != stamp:
            raise Stale()
        code = 0
    except Stale:
        code = 3
        result['reason'] = 'SNAPSHOT_CHANGED'
    except (ValueError, OSError, RuntimeError, OverflowError, EOFError, zipfile.BadZipFile,
            zipfile.LargeZipFile, struct.error, zlib.error, NotImplementedError):
        code = 2
        result['reason'] = 'INCOMPLETE_OR_UNSUPPORTED'
    if scan.unknown:
        result['unchecked'] = scan.unknown
        code = 2
    if scan.issues:
        code = 1
    if code == 0:
        result['scopeSha256'] = stamp
        if single:
            result['sha256'] = single
    result.update(status=['NO_MATCH', 'BLOCK', 'UNVERIFIED', 'STALE'][code], files=scan.files)
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == '__main__':
    sys.exit(main())
