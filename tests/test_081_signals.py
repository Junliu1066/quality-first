"""Regression probes for independent evidence, ownership and offline review routing."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stack_go
import test_system
import advisor
import brief
import journey


class Receipts(unittest.TestCase):
    def test_independent_wrong_value_survives_bad_window_but_not_bad_identity(self):
        step = test_system.work(test_system.trace())
        request = dict(run='one', steps=[dict(ticket='ticket')])
        event = dict(ticket='ticket', action='run', entry='digest', effects=['extra'],
                     observed={'output': {'done': False}})

        def compare(receipt):
            return journey.compare(request, dict(run='one', events=[receipt]), dict(steps=[step]), 'digest')

        for patch in ({}, {'trace': None}, {'trace': dict(test_system.observation(), stop=4)}):
            with self.subTest(patch=patch):
                diff, exact, count = compare(event | patch)
                self.assertEqual((exact, count), (False, 0))
                self.assertEqual([(d['channel'], d['field']) for d in diff],
                                 [('output', 'done'), ('effects', 'sequence')])
        for name in ('entry', 'ticket', 'action'):
            self.assertEqual(compare(event | {'trace': test_system.observation(), name: 'foreign'}), ([], False, 0))

    def test_only_shared_windows_define_cross_step_aliases(self):
        a, b = test_system.sample(), dict(test_system.sample(), id='other')
        left, right = (rule['cases']['two']['steps'] for rule in (a, b))
        left.insert(0, test_system.work(dict(test_system.trace(), probe='left', layout={'x': 'one'})))
        right.insert(0, test_system.work(dict(test_system.trace(), probe='right', layout={'x': 'two', 'y': 'three'})))
        self.assertEqual(journey.conflicts([a, b]), set())
        right[1]['trace']['layout']['writer'] = 'new'
        self.assertEqual(journey.conflicts([a, b]), {'routing', 'other'})
        right[1]['trace']['layout']['reader'] = 'new'
        left.append(test_system.work(dict(test_system.trace(), probe='end')))
        right.append(test_system.work(dict(test_system.trace(), probe='end')))
        self.assertEqual(journey.conflicts([a, b]), {'routing', 'other'})
        right[2]['trace']['layout'] = {'reader': 'new', 'writer': 'new'}
        self.assertEqual(journey.conflicts([a, b]), set())


GO = b'''package sample
func update(s *State) {
    ((s.Count)) = 1
    (s.Total) += 2
    (s.Next)++
    (s.Flags) &^= 4
    (s.Mask) <<= 1
    value := (s.Read) == 1
    sink(s.Argument)
    *lookup(s.Key) = 3
}
'''


def check_writes(check, tool):
    facts = test_stack_go.scan({'update.go': GO}, tool)['update.go']
    check.assertEqual(facts.engine, 'go/parser' if tool else 'go-lexical')
    check.assertEqual(set(facts.writes), {('s', k) for k in ('Count', 'Total', 'Next', 'Flags', 'Mask')})
    check.assertIn(('s', 'Read'), facts.reads)


class Signals(unittest.TestCase):
    def test_lexical_writes(self):
        check_writes(self, None)

    def test_matching_reason_not_equivalence_or_unrelated_reading(self):
        findings = [dict(code='DUPLICATE_DECISION', level='warn', domain='engineering'),
                    dict(code='TEST_BEHAVIOR_CHANGED', level='gap', domain='engineering')]
        findings[0]['path'] = 'pkg/update.go'
        result = dict(subject='subject', coverage=[dict(stack='go'), dict(stack='python')], findings=findings)
        tasks = {t['stack']: t for t in advisor.agenda(result)}
        self.assertIn('条件项', tasks['go']['probe'])
        self.assertIn('不代表', tasks['go']['probe'])
        self.assertNotIn('语法树匹配', tasks['python']['probe'])
        for task in tasks.values():
            self.assertEqual((task['references'], task['topics']), ([], []))

    def test_summary_guides(self):
        findings = [dict(code='DUPLICATE_DECISION', level='warn', domain='engineering'),
                    dict(code='TEST_BEHAVIOR_CHANGED', level='gap', domain='engineering')]
        groups = brief.summarize(dict(subject='subject', findings=findings))['groups']
        self.assertEqual({g['code']: g.get('guide') for g in groups}, {
            'DUPLICATE_DECISION': 'references/architecture.md', 'TEST_BEHAVIOR_CHANGED': 'references/challenge.md'})

    def test_match_explicit_local_pair_and_reject_candidate_or_stale_input(self):
        card = dict(stack='python', topic='queue', source='jobs.py', test='test_jobs.py', avoid='single process')
        command = [sys.executable, '-IB', test_stack_go.SKILL / 'scripts/benchmark.py', 'match']
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'project'
            root.mkdir()
            (root / 'jobs.py').touch()
            data = json.dumps([dict(card, private='not-for-output')]).encode()
            digest = hashlib.sha256(data).hexdigest()
            for file, pin, code in [(Path(temp) / 'local.json', digest, 0), (root / 'local.json', digest, 2),
                                    (Path(temp) / 'local.json', '0' * 64, 2)]:
                file.write_bytes(data)
                result = subprocess.run(command + ['--project', root, '--topic', 'queue', '--local', file,
                                                    '--local-sha256', pin], capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                output = json.loads(result.stdout)
                if code:
                    self.assertEqual(output['status'], 'UNVERIFIED')
                else:
                    self.assertEqual(output['references'], [card])


if __name__ == '__main__':
    check_writes(unittest.TestCase(), Path(sys.argv[1]))
