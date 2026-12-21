"""Reproduce a semantic merge conflict and a separate ownership violation offline."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CLI = Path(__file__).resolve().parent / 'skills/quality-first/pr/review.py'
TESTS = '''import unittest
from options import width
from layout import columns

class Layout(unittest.TestCase):
    def test_contract(self):
        self.assertEqual(columns(width()), 3)

    def test_wide(self):
        self.assertEqual(columns(800), 8)

    def test_reject(self):
        with self.assertRaises(ValueError):
            columns(-1)
'''
LAYOUT = '''def columns(size):
    if int(size) < 0:
        raise ValueError
    return int(size) // 100
'''


def check(code, *args):
    process = subprocess.run([sys.executable, '-IB', CLI, *args, '--json'],
                             capture_output=True, timeout=40)
    result = json.loads(process.stdout)
    if process.returncode != code or process.stderr or result['authorized'] is not False:
        raise RuntimeError('unexpected inspection outcome')
    return result


def integration(folder):
    repo = folder / 'responsive'
    repo.mkdir()

    def git(*args):
        env = dict(HOME=str(folder), PATH=os.defpath, GIT_CONFIG_NOSYSTEM='1',
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='')
        return subprocess.check_output(['/usr/bin/git', '-c', 'user.name=Fixture', '-c', 'user.email=',
                                        '-c', 'core.hooksPath=' + os.devnull, *args],
                                       cwd=repo, env=env, stderr=subprocess.PIPE, timeout=10).decode().strip()

    def commit(name, contents):
        (repo / name).write_text(contents, encoding='utf-8')
        git('add', '-A')
        git('commit', '-qm', 'fixture')
        return git('rev-parse', 'HEAD')

    git('init', '--template=', '-b', 'stable')
    (repo / 'layout.py').write_text(LAYOUT)
    (repo / 'test_grid.py').write_text(TESTS)
    ancestor = commit('options.py', 'def width(): return 300')
    base = commit('layout.py', LAYOUT.replace('int(size) //', 'size //'))
    git('checkout', '-qb', 'new-input', ancestor)
    rules = folder / 'layout.json'
    required = ['test_grid.Layout.test_' + suffix for suffix in ('contract', 'wide', 'reject')]
    rules.write_text(json.dumps(dict(schema=1, intent='GRID-1', scope=['options.py'],
                                     checks=dict(runner='python', required=required))))
    for revision, expected in [('"300"', 'BLOCK'), ('3 * 100', 'SCOPED_CHECK')]:
        head = commit('options.py', 'def width(): return ' + revision)
        args = [repo, '--base', base, '--head', head, '--policy', rules]
        pin = check(2, *args)['subject']
        result = check(int(expected == 'BLOCK'), *args, '--expect', pin, '--managed')
        runs = result['runs']
        statuses = [r['status'] for r in runs]
        if expected == 'BLOCK':
            if (result['conflicts'] or statuses != ['MATCH', 'MATCH', 'BLOCK'] or
                    runs[-1]['failed'] != [required[0]] or runs[-1]['passed'] != 2 or
                    not any(item['code'] == 'INTEGRATION_REGRESSION' for item in result['findings'])):
                raise RuntimeError('wrong failure')
            print('布局 · 两分支各自正常，组合后类型不兼容，另两项仍通过：INTEGRATION_REGRESSION')
        elif statuses == ['MATCH'] * 4 and result['status'] == expected:
            print('布局 · 修复后双方与两轮组合共四次匹配：SCOPED_CHECK')
        else:
            raise RuntimeError('missing control')


def ownership(folder):
    before, after = folder / 'original', folder / 'candidate'
    for path in (before, after):
        path.mkdir()
        (path / 'library.py').write_text('def save(doc): doc.revision += 1')
    (after / 'viewer.py').write_text('def preview(doc): doc.revision = 0')
    rules = folder / 'editor.json'
    rules.write_text(json.dumps(dict(schema=1, modules={'edit': ['library.py'], 'read': ['viewer.py']},
                                     writers={'revision': 'edit'})))
    result = check(1, after, '--before', before, '--policy', rules, '--locations')
    if not any(f['code'] == 'UNAUTHORIZED_WRITE' and f['path'] == 'viewer.py' and f['line'] == 1
               for f in result['findings']):
        raise RuntimeError('wrong owner')
    print('文档 · 预览新增了只允许编辑模块执行的写入：UNAUTHORIZED_WRITE')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        sandbox = Path(temp).resolve()
        ownership(sandbox)
        integration(sandbox)
