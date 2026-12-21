import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
import github  # noqa: E402

BASE, HEAD, OLD, TREE = ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40)
REPO = 'fixture/sample'
MERGE = 'e' * 40


def connection(*nodes):
    return {'nodes': list(nodes), 'totalCount': len(nodes),
            'pageInfo': {'hasNextPage': False, 'endCursor': None}}


def ref(name, sha, tree):
    return {'name': name, 'target': {'oid': sha, 'tree': {'oid': tree}}}


def pull(number, name, sha):
    return {'number': number, 'headRefName': name, 'headRefOid': sha,
            'headRepository': {'nameWithOwner': REPO}, 'baseRefOid': BASE,
            'baseRefName': 'main', 'isDraft': False, 'state': 'OPEN',
            'mergeable': 'MERGEABLE', 'changedFiles': 1}


def comparison(base, ahead, behind):
    return {'base_commit': {'sha': base}, 'ahead_by': ahead, 'behind_by': behind}


def actor(role):
    return dict.fromkeys(['login'], 'private-' + role) | {'__typename': 'User'}


class GithubTest(unittest.TestCase):
    def setUp(self):
        self.refs = connection(ref('main', BASE, TREE), ref('private-topic', HEAD, OLD))
        self.pr = pull(7, 'private-topic', HEAD)
        self.open = connection(self.pr)
        self.merged = connection()
        self.review = {'state': 'APPROVED', 'author': actor('peer'),
                       'commit': {'oid': HEAD}}
        self.detail = {**self.pr, 'reviewDecision': 'APPROVED', 'author': actor('author'),
                       'potentialMergeCommit': {'oid': MERGE, 'tree': {'oid': OLD},
                                                'parents': connection({'oid': BASE}, {'oid': HEAD})},
                       'latestOpinionatedReviews': connection(self.review),
                       'reviewThreads': connection({'isResolved': True})}
        self.check_run = {'name': 'private-job', 'app': {'id': 42}, 'status': 'completed',
                    'head_sha': HEAD, 'conclusion': 'success'}
        self.rest = {
            f'compare/{BASE}...{HEAD}': comparison(BASE, 1, 0),
            'pulls/7/files': [{'filename': 'private-file'}],
            'branches/main/protection': {
                'required_pull_request_reviews': {'required_approving_review_count': 1},
                'required_status_checks': {'contexts': ['private-job'],
                                           'checks': [{'context': 'private-job', 'app_id': 42}]}},
            'collaborators/private-peer/permission': {'permission': 'write', **dict.fromkeys(['user'], actor('peer'))},
            f'commits/{HEAD}/check-runs': {'total_count': 1, 'check_runs': [self.check_run]},
            f'commits/{HEAD}/status': {'sha': HEAD, 'total_count': 0, 'statuses': []},
            f'commits/{MERGE}/status': {'sha': MERGE, 'total_count': 0, 'statuses': []},
            f'commits/{MERGE}/check-runs': {'total_count': 1,
                                          'check_runs': [{**self.check_run, 'head_sha': MERGE}]},
        }
        self.reads = 0
        self.drift = False
        self.command = self.enterContext(patch('subprocess.run', side_effect=self.response))
        self.enterContext(patch.object(github, '_executable', return_value='/usr/bin/gh'))

    def response(self, argv, **opts):
        self.assertEqual(argv[:4], ['/usr/bin/gh', 'api', '--hostname', 'github.com'])
        self.assertEqual(opts['cwd'], '/')
        self.assertNotIn('GH_DEBUG', opts['env'])
        self.assertNotIn('GH_CONFIG_DIR', opts['env'])
        self.assertEqual(opts['env']['GH_PROMPT_DISABLED'], '1')
        self.assertGreater(opts['timeout'], 0)
        if argv[-1] == 'graphql':
            self.assertEqual(argv[4:], ['--method', 'POST', '--input', '-', 'graphql'])
            payload = json.loads(opts['input'])
            query = payload['query']
            self.assertTrue(query.startswith('query '))
            self.assertEqual(query.count('{'), query.count('}'))
            self.assertNotIn('mutation', query)
            self.assertNotIn('private', query)
            if 'refs(' in query:
                self.reads += 1
                if self.drift and self.reads == 2:
                    self.refs['nodes'][0] = ref('main', OLD, TREE)
                data = {'refs': self.refs if payload['variables']['cursor'] is None else self.next_refs}
            elif 'pullRequests(' in query:
                data = {'pullRequests': self.merged if 'MERGED' in query else self.open}
            else:
                data = {'pullRequest': self.detail}
            result = {'data': {'repository': {'nameWithOwner': REPO, 'visibility': 'PUBLIC', **data}}}
        else:
            self.assertEqual(argv[4:6], ['--method', 'GET'])
            self.assertTrue(argv[-1].startswith('repos/fixture/sample/'))
            result = self.rest[argv[-1].split('?')[0].removeprefix('repos/fixture/sample/')]
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(result).encode())

    def collect(self, number=None):
        with patch.dict(os.environ, {'GH_DEBUG': 'api', 'GH_CONFIG_DIR': 'private'}):
            result = github.collect(REPO, 'main', number)
        self.assertNotIn('private', json.dumps(result))
        return result

    def test_overview(self):
        result = self.collect()
        self.assertIsNone(result['head'])
        self.assertEqual(result['base'], BASE)
        self.assertEqual(result['findings'], [])
        self.assertEqual(result['branches'][1], {'sha': 'bbbbbbbbbbbb', 'state': 'advanced',
                                               'ahead': 1, 'behind': 0, 'sameTree': False})
        self.assertEqual(result['pulls'][0]['number'], 7)
        self.assertEqual(self.reads, 2)

    def test_equivalent(self):
        self.refs['nodes'][1] = ref('private-topic', HEAD, TREE)
        self.rest[f'compare/{BASE}...{HEAD}'] = comparison(BASE, 5, 3)
        row = self.collect()['branches'][1]
        self.assertEqual(row['state'], 'equivalent')
        self.assertEqual(row['behind'], 3)
        self.assertIs(row['sameTree'], True)

    def test_merged(self):
        self.open = connection()
        self.rest[f'compare/{BASE}...{HEAD}'] = comparison(BASE, 5, 3)
        history = {**self.pr, 'state': 'MERGED', 'number': 3, 'mergeCommit': {'oid': BASE}}
        self.merged = connection(history)
        self.assertEqual(self.collect()['branches'][1]['state'], 'merged')
        history['headRefOid'] = OLD
        self.rest[f'compare/{OLD}...{HEAD}'] = comparison(OLD, 1, 0)
        self.assertEqual(self.collect()['branches'][1]['state'], 'after_merge')
        self.refs['nodes'][1] = ref('private-topic', HEAD, TREE)
        row = self.collect()['branches'][1]
        self.assertEqual(row['state'], 'equivalent')
        self.assertTrue(row['sameTree'])
        self.refs['nodes'][1] = ref('private-topic', HEAD, OLD)
        history['headRepository'] = {'nameWithOwner': 'private/fork'}
        self.assertEqual(self.collect()['branches'][1]['state'], 'diverged')

    def test_overlap(self):
        other = pull(9, 'private-two', OLD)
        other.update(mergeable='CONFLICTING', headRepository={'nameWithOwner': 'private/fork'})
        self.open = connection(self.pr, other)
        self.rest['pulls/9/files'] = [{'filename': 'private-next', 'previous_filename': 'private-file'}]
        result = self.collect()
        self.assertEqual(result['pulls'][0]['overlap'], [9])
        self.assertEqual(result['pulls'][1]['state'], 'conflict')
        self.assertFalse(result['pulls'][1]['sameRepo'])
        self.assertIn('GITHUB_OVERLAP', {item['code'] for item in result['findings']})

    def test_stale(self):
        self.review['commit']['oid'] = OLD
        self.check_run['conclusion'] = 'skipped'
        result = self.collect(7)
        reasons = {item['code'] for item in result['findings']}
        self.assertIn('GITHUB_APPROVAL_MISSING', reasons)
        self.assertIn('GITHUB_CHECK_UNSUCCESSFUL', reasons)
        self.review['commit']['oid'] = HEAD
        self.check_run['conclusion'] = 'success'
        self.rest['collaborators/private-peer/permission']['permission'] = 'read'
        self.check_run['app']['id'] = 13
        reasons = {item['code'] for item in self.collect(7)['findings']}
        self.assertIn('GITHUB_APPROVAL_MISSING', reasons)
        self.assertIn('GITHUB_CHECK_SOURCE', reasons)

    def test_current(self):
        result = self.collect(7)
        self.assertEqual(result['head'], HEAD)
        self.assertEqual(result['findings'], [])
        self.detail['reviewThreads'] = connection({'isResolved': False})
        self.assertIn('GITHUB_DISCUSSION', {item['code'] for item in self.collect(7)['findings']})

    def test_drift(self):
        self.drift = True
        with self.assertRaisesRegex(ValueError, '^GITHUB_STALE$'):
            self.collect()

    def test_merge_checks(self):
        self.rest[f'commits/{MERGE}/check-runs']['check_runs'][0]['conclusion'] = 'failure'
        result = self.collect(7)
        self.assertIn({'code': 'GITHUB_CHECK_UNSUCCESSFUL', 'level': 'block'}, result['findings'])
        self.assertEqual(result['mergeTree'], OLD)
        self.detail['potentialMergeCommit']['parents']['nodes'][0]['oid'] = OLD
        with self.assertRaisesRegex(ValueError, '^GITHUB_STALE$'):
            self.collect(7)
        self.detail['potentialMergeCommit'] = None
        result = self.collect(7)
        self.assertIsNone(result['mergeTree'])
        self.assertIn({'code': 'GITHUB_MERGE_UNKNOWN', 'level': 'gap'}, result['findings'])

    def test_check_race(self):
        def rerun(argv, **opts):
            result = self.response(argv, **opts)
            if f'commits/{HEAD}/check-runs' in argv[-1]:
                self.check_run['conclusion'] = 'failure'
            return result
        self.command.side_effect = rerun
        with self.assertRaisesRegex(ValueError, '^GITHUB_STALE$'):
            self.collect(7)

    def test_pagination(self):
        self.next_refs = connection(self.refs['nodes'].pop())
        self.next_refs['totalCount'] = 2
        self.refs['pageInfo'] = {'hasNextPage': True, 'endCursor': 'private-cursor'}
        self.assertEqual(len(self.collect()['branches']), 2)
        self.assertEqual(self.reads, 4)
        self.detail['reviewThreads']['pageInfo']['hasNextPage'] = True
        with self.assertRaisesRegex(ValueError, '^GITHUB_INCOMPLETE$'):
            self.collect(7)

    def test_cross_repo(self):
        self.pr['headRepository']['nameWithOwner'] = 'private/fork'
        result = self.collect(7)
        self.assertIn({'code': 'GITHUB_CROSS_REPO', 'level': 'gap'}, result['findings'])
        self.assertIsNone(result['mergeTree'])
        self.assertFalse(any('/permission' in call.args[0][-1] for call in self.command.call_args_list))

    def test_guards(self):
        self.detail['author'] = self.review['author']
        self.rest['branches/main/protection']['required_status_checks'] = None
        result = self.collect(7)
        self.assertIn({'code': 'GITHUB_APPROVAL_MISSING', 'level': 'gap'}, result['findings'])
        self.assertIn({'code': 'GITHUB_PROTECTION', 'level': 'gap'}, result['findings'])
        self.command.side_effect = None
        self.command.return_value = subprocess.CompletedProcess([], 0, stdout=b'{"errors":["private"]}')
        with self.assertRaisesRegex(ValueError, '^GITHUB_INCOMPLETE$'):
            self.collect()

    def test_incomplete(self):
        self.open['pageInfo']['hasNextPage'] = True
        with self.assertRaisesRegex(ValueError, '^GITHUB_INCOMPLETE$'):
            self.collect()
        self.command.side_effect = subprocess.TimeoutExpired('private', 1)
        with self.assertRaisesRegex(ValueError, '^GITHUB_INCOMPLETE$'):
            self.collect()

    def test_inputs(self):
        for args in [('a/..', 'main'), ('-R/b', 'main'), (REPO, '../main'),
                     (REPO, 'main?op=x'), (REPO, 'main', True), (REPO, 'main', -1)]:
            with self.assertRaisesRegex(ValueError, '^GITHUB_INPUT$'):
                github.collect(*args)
        self.command.assert_not_called()
