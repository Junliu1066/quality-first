"""Local project notebook. Observations are never approvals or executable input."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from memory_store import notebook, require, rows, safe_text  # noqa: E402
from memory_run import run  # noqa: E402
from memory_notes import record  # noqa: E402
import memory_learning  # noqa: E402


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('Invalid notebook arguments') from None


def main():
    parser = PrivateParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('module')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('recall', 'history'):
        commands.add_parser(name)
    memory_learning.register(commands)
    commands.add_parser('propose').add_argument('summary')
    commands.add_parser('confirm').add_argument('revision', type=int)
    bug = commands.add_parser('bug')
    bug.add_argument('ticket')
    bug.add_argument('summary')
    test = commands.add_parser('run')
    test.add_argument('source', type=Path)
    test.add_argument('--policy', type=Path, required=True)
    test.add_argument('--trusted-adapter', type=Path, required=True)
    args = parser.parse_args()
    root = args.project.resolve(strict=True)
    require(root.is_dir() and re.fullmatch('[A-Za-z0-9_.-]{1,64}', args.module), 'Invalid project or module')
    module = args.module
    safe_text(module)
    if args.command == 'learn':
        return memory_learning.learn(args, root)
    if args.command == 'run':
        return run(args, root)
    if args.command in ('recall', 'history'):
        with notebook(root, False) as db:
            keys = [] if db is None else [r[0] for r in db.execute(
                'SELECT DISTINCT module FROM events WHERE module=? OR instr(module,?)=1 ORDER BY module',
                (module, module + '/'))]
            records = [r for k in keys for r in rows(db, k, args.command == 'history')]
            if args.command == 'recall':
                memory_learning.recall(records)
            return 0, {'advisory': True, 'records': records}
    return record(args, root, module)


if __name__ == '__main__':
    try:
        code, output = main()
    except (ValueError, OSError, EOFError, sqlite3.Error, RuntimeError, SyntaxError, subprocess.TimeoutExpired):
        code, output = 2, {'status': 'UNVERIFIED'}
    output['authorized'] = False
    print(json.dumps(output, ensure_ascii=False, indent=2))
    sys.exit(code)
