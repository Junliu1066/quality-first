"""Synthetic inventory: use the same input at storage, serialization and both readers."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
SKILL = HERE / 'skills' / 'quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
import stacks  # noqa: E402

PRODUCER = '''package main
import ("encoding/json"; "os")
type Row struct { Count int `json:"itemCount"` }
func main() {
    var inputs []int
    if err := json.NewDecoder(os.Stdin).Decode(&inputs); err != nil { panic(err) }
    rows := []Row{}
    for _, count := range inputs {
        if count >= 0 { rows = append(rows, Row{Count:count}) }
    }
    if err := json.NewEncoder(os.Stdout).Encode(rows); err != nil { panic(err) }
}
'''
READER = '''import json, sys
print(json.dumps([row.get("itemCount", "missing") for row in json.load(sys.stdin)]))
'''
VIEW = '''const rows = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(rows.map(row => row.itemCount ?? 'missing')));
'''
SCHEMA = 'CREATE TABLE shelf (qty INTEGER); INSERT INTO shelf VALUES (0),(7),(-1);'
FAULT = PRODUCER.replace('itemCount', 'itemCount,omitempty')


def static_check(root):
    for folder, producer in [('old', PRODUCER), ('new', FAULT)]:
        directory = root / folder
        directory.mkdir()
        for name, text in {'model.go': producer, 'report.py': READER, 'view.cjs': VIEW,
                           'annual.py': 'import report', 'other.js': 'const label = data.title;'}.items():
            (directory / name).write_text(text, encoding='utf-8')
    process = subprocess.run([sys.executable, '-IB', SKILL / 'pr/review.py', root / 'new', '--before', root / 'old',
                              '--json', '--locations'], capture_output=True, timeout=20)
    result = json.loads(process.stdout)
    if (process.returncode != 2 or result['status'] != 'UNVERIFIED' or result['authorized'] or result['runs']
            or set(result['affected']) != {'annual.py', 'model.go', 'report.py', 'view.cjs'}
            or not any(f['code'] == 'GO_JSON_OMIT' for f in result['findings'])):
        raise RuntimeError('unexpected change scope')
    print('静态 · GO_JSON_OMIT → JS 展示、Python 报表及上层入口；无关模块不在范围 · UNVERIFIED')


def native(root):
    tool, node = (stacks._system(name, [root]) for name in ('go', 'node'))
    if not tool or not node:
        sys.exit('需要受信的本机 Go 和 Node；实测未完成')
    env = dict(HOME=str(root), GOCACHE=str(root / 'cache'), TMPDIR=str(root), GOENV='off',
               GO111MODULE='off', GOWORK='off', GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off',
               CGO_ENABLED='0', PATH=os.defpath)

    def run(argv, data=b''):
        return subprocess.run(argv, input=data, env=env, cwd=root, capture_output=True,
                              timeout=90, check=True).stdout

    for folder, expected in [('new', ['missing', 7]), ('old', [0, 7]), ('old', [0, 7])]:
        # Only code authored in this file is run; external inputs are not accepted.
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(SCHEMA)
            counts = [r[0] for r in db.execute('SELECT qty FROM shelf ORDER BY rowid')]
            if counts != [0, 7, -1]:
                raise RuntimeError('wrong input')
            wire = run([tool, 'run', '-buildvcs=false', root / folder / 'model.go'], json.dumps(counts).encode())
            page = json.loads(run([node, root / folder / 'view.cjs'], wire))
            export = json.loads(run([sys.executable, '-ISB', root / folder / 'report.py'], wire))
            expected_wire = [{}, {'itemCount': 7}] if folder == 'new' else [{'itemCount': 0}, {'itemCount': 7}]
            if (json.dumps(json.loads(wire)) != json.dumps(expected_wire) or json.dumps(page) != json.dumps(expected)
                    or json.dumps(export) != json.dumps(expected) or db.total_changes != 3):
                raise RuntimeError('unexpected cross-stack behavior')
        label = '错误版' if folder == 'new' else '保留字段版'
        print(f'{label} · SQLite → Go → JS {page} / Python {export}；负数已排除')


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['--native']):
        sys.exit(2)
    with tempfile.TemporaryDirectory(dir='/tmp') as temp:
        root = Path(temp).resolve()
        static_check(root)
        if sys.argv[1:]:
            native(root)
