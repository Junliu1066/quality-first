"""Run the parser checks with an absolute trusted Go path, like test_stack_go.py."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import architecture  # noqa: E402
import stacks  # noqa: E402


READ = b'''package rangecheck
func (r Reader) Load() {
    if r.Low == r.High || !valid(r.Low) || (r.High != 0 && !valid(r.High)) { return }
}
'''
SAVE = b'''package rangecheck
func (w Writer) Save() {
    if !valid(w.Low) || (w.High != 0 && (!valid(w.High) || w.High == w.Low)) { return }
}
'''


def findings(before, after, tools):
    changed = {p for p in after if before.get(p) != after[p]}
    indexes = [stacks.index(files, tools) for files in (before, after)]
    result = architecture.analyze(before, after, changed, {}, indexes=indexes)
    return result['findings']


class RuleOwners(unittest.TestCase):
    def test_lexical_retains_gap(self):
        issues = findings({'a.go': READ}, {'a.go': READ, 'b.go': SAVE}, {})
        self.assertEqual([(f['code'], f['level']) for f in issues], [('UNSUPPORTED_SOURCE', 'gap')])


def native_checks(tool):
    check = unittest.TestCase()
    tools = {'go': tool}
    base = {'a.go': READ}
    both = {**base, 'b.go': SAVE}
    check.assertEqual(findings(base, both, tools), [dict(code='DUPLICATE_DECISION', level='warn',
                                                        path='b.go', line=3, related=['a.go'])])
    merged = {'a.go': READ + SAVE.split(b'\n', 1)[1]}
    check.assertEqual(findings(base, merged, tools), [dict(code='DUPLICATE_DECISION', level='warn',
                                                          path='a.go', line=6, related=[])])
    check.assertEqual(findings(both, {**both, 'b.go': b'\n' + SAVE}, tools), [])
    shared = {p: src.split(b'if ')[0] + b'if !allowed(cfg) { return }\n}' for p, src in both.items()}
    check.assertEqual(findings(base, shared, tools), [])
    for path, src in [('b_test.go', SAVE), ('other/b.go', SAVE), ('b.go', SAVE.replace(b'0', b'1')),
                      ('b.go', SAVE.replace(b'&&', b'||')), ('b.go', SAVE.replace(b'valid', b'other'))]:
        check.assertEqual(findings(base, {**base, path: src}, tools), [])


if __name__ == '__main__':
    native_checks(Path(sys.argv[1]))
