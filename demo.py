"""Run real preflight processes against disposable, synthetic shop revisions."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
CHECK = ROOT / 'skills/quality-first/scripts/check.py'
EXAMPLES = ROOT / 'examples'


def execute(source, adapter=EXAMPLES / 'adapter.py', policy=EXAMPLES / 'policy.json', expected=None):
    argv = [sys.executable, '-IB', CHECK, source, '--policy', policy, '--trusted-adapter', adapter]
    if expected is not None:
        argv.extend(['--expect', expected])
    proc = subprocess.run(argv, capture_output=True, timeout=100)
    result = json.loads(proc.stdout)
    if proc.returncode != {'LOCAL_PASS': 0, 'BLOCK': 1, 'UNVERIFIED': 2, 'STALE': 3}[result['status']]:
        raise RuntimeError('exit code mismatch')
    return result


def show(label, result, expected):
    print(f"{label:12} {result['status']}")
    if result['status'] != expected:
        raise RuntimeError(result)
    for item in result.get('findings', []):
        if 'path' in item:
            print('  architecture:', ' -> '.join(item['path']))
        else:
            print('  writers:', ', '.join(f"{r['function']}:{r['line']}" for r in item['writerCheck']['locations']))
    for group, info in result.get('groups', {}).items():
        print(' ', group, ', '.join(info['failed']) or f"{len(info['tested'])} passed")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'shop'
        shutil.copytree(EXAMPLES / 'shop', root)
        (root / 'ui.py').write_text('import service\nimport helper\n\ndef render(view, n):\n    view.total = service.total(n)\n\ndef click(view, log=[]):\n    view.total = 0\n')
        (root / 'pricing.py').write_text('def price(n):\n    return n * 100 - (100 if n == 12 else 0) if n else "0"\n')
        show('Broken', execute(root), 'BLOCK')
        shutil.copytree(EXAMPLES / 'shop', root, dirs_exist_ok=True)
        clean = execute(root)
        show('Repaired', clean, 'LOCAL_PASS')
        (root / 'ui.py').write_text('# changed after review\n')
        show('Edited', execute(root, expected=clean['subject']), 'STALE')
        empty = Path(tmp) / 'empty.py'
        empty.write_text('print("{}")\n')
        show('Empty suite', execute(root, adapter=empty), 'UNVERIFIED')


if __name__ == '__main__':
    main()
