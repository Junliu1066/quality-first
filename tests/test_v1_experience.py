"""Exercise the installed reader, not an imitation of its scoring code."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
CLI = SKILL / 'scripts/experience.py'


class Experience(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.project = self.home / 'private-workspace'
        self.project.mkdir()
        (self.project / 'never_import.py').write_text('raise RuntimeError("must not execute")')

    def query(self, *args, status='CANDIDATES'):
        result = subprocess.run([sys.executable, '-IB', CLI, *args], cwd=self.project, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.returncode, 0 if status == 'CANDIDATES' else 2)
        self.assertNotIn(str(self.project), result.stdout)
        output = json.loads(result.stdout)
        self.assertEqual(output['status'], status)
        self.assertFalse(output['authorized'])
        self.assertTrue(output['advisory'])
        cards = output['references']
        self.assertEqual(bool(cards), status == 'CANDIDATES')
        self.assertLessEqual(len(cards), 3)
        self.assertEqual(len(cards), len({c['id'] for c in cards}))
        return output

    def test_natural_question_finds_paired_source_and_a_way_to_disprove(self):
        result = self.query('--project', self.project, '--task', 'Django 嵌套事务回滚后通知已经发出')
        self.assertIn('python', result['profile']['languages'])
        card = result['references'][0]
        self.assertEqual(card['repo'], 'django/django')
        self.assertIn('django/db/transaction.py#L', card['source'])
        self.assertIn('tests/transactions/tests.py#L', card['test'])
        self.assertIn('保存点', card['probe'])
        self.assertIn('外部消息', card['avoid'])
        self.assertTrue(card['why'])
        self.assertIn('change', card)

    def test_no_reference_for_unrelated_task_even_with_language_and_private_inputs(self):
        for text in ('写一首关于雪山的小诗', 'monogram stencil composition', '把此段话翻译成葡萄牙语'):
            self.query('--project', self.project, '--task', text, status='NO_REFERENCE')
        self.query('--stack', 'not-in-index', '--topic', 'unlisted-phrase', status='NO_REFERENCE')
        self.query('--not-an-option', 'PRIVATE_PAYLOAD', status='UNVERIFIED')
        self.query('--project', self.home / 'absent', '--task', '退款', status='UNVERIFIED')

    def test_technical_context_does_not_block_cross_language_lessons(self):
        result = self.query('--stack', 'swift', '--task', 'CSV export: check buffered write failure on flush')
        card = next(r for r in result['references'] if r['repo'] == 'golang/go')
        self.assertTrue(card['crossStack'])
        self.assertTrue(card['avoid'])
        self.assertNotIn('terms', card)

    def test_react_list_identity_before_unrelated_ui_detail(self):
        (self.project / 'package.json').write_text('{"dependencies":{"react":"19"}}')
        (self.project / 'list.tsx').touch()
        a = self.query('--project', self.project, '--task', '列表重排后输入框串行')
        self.assertIn('react', a['profile']['frameworks'])
        self.assertEqual(a['references'][0]['repo'], 'facebook/react')
        self.assertEqual(a, self.query('--project', self.project, '--task', '列表重排后输入框串行'))

    def test_local_pair_needs_a_pin_and_cannot_be_sourced_from_the_project(self):
        pair = dict(stack='python', topic='transaction', source='app/save.py', test='tests/check.py',
                    avoid='不覆盖外部通知')
        local = self.home / 'references.json'
        local.write_text(json.dumps([pair]))
        digest = hashlib.sha256(local.read_bytes()).hexdigest()
        inside = self.project / 'cards.json'
        inside.write_bytes(local.read_bytes())
        args = ['--project', self.project, '--topic', 'transaction', '--local']
        self.query(*args, local, status='UNVERIFIED')
        for file, pin in [(local, 'a' * 64), (inside, digest)]:
            self.query(*args, file, '--local-sha256', pin, status='UNVERIFIED')
        refs = self.query(*args, local, '--local-sha256', digest)['references']
        self.assertEqual(refs[0]['level'], 'local')
        self.assertEqual(refs[0]['source'], 'app/save.py')
        self.assertNotIn('app/save.py', str(self.query('--project', self.project, '--topic', 'transaction')))
        pair['source'] = '../outside.py'
        local.write_text(json.dumps([pair]))
        self.query(*args, local, '--local-sha256', hashlib.sha256(local.read_bytes()).hexdigest(), status='UNVERIFIED')

    def test_local_reference_ancestry_compares_physical_directory_identity(self):
        nested = self.project / 'notes' / 'nested'
        nested.mkdir(parents=True)
        file = nested / 'pairs.json'
        file.write_text(json.dumps([dict(stack='python', topic='queue', source='jobs.py',
                                         test='test_jobs.py', avoid='本地示例')]))
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        alias = self.project.with_name(self.project.name.upper())
        paths = [Path('/' + str(file))]
        if alias.exists() and alias.samefile(self.project):
            paths.append(alias / file.relative_to(self.project))
        for path in paths:
            with self.subTest(anchor=path.anchor):
                self.assertTrue(path.samefile(file))
                self.query('--project', self.project, '--topic', 'queue', '--local', path,
                           '--local-sha256', digest, status='UNVERIFIED')

    def test_local_pair_has_two_portably_distinct_paths(self):
        pairs = self.home / 'local.json'
        for test in ['APP/SAVE.PY', 'app/ｓave.py']:
            with self.subTest(test=test):
                pairs.write_text(json.dumps([dict(stack='python', topic='queue', source='app/save.py',
                                                  test=test, avoid='合成例')]))
                self.query('--project', self.project, '--topic', 'queue', '--local', pairs,
                           '--local-sha256', hashlib.sha256(pairs.read_bytes()).hexdigest(), status='UNVERIFIED')

    def test_decoupling_signal_is_only_a_lead(self):
        output = self.query('--finding', 'DECISION_DIVERGENCE')
        self.assertTrue(any('architecture' in c['topic'] for c in output['references']))
        self.assertNotIn('assessment', output)
        self.query('--finding', 'fake-unrecognized-command', status='UNVERIFIED')

    def test_failure_has_a_stable_incomplete_profile_and_no_guides(self):
        result = self.query('--project', self.home / 'gone', '--task', '导出', status='UNVERIFIED')
        self.assertEqual(result['profile'], dict(languages=[], frameworks=[], platforms=[], stores=[],
                                                signals=[], partial=True))
        self.assertEqual(result['guides'], [])

    def test_ancestor_symlink_is_not_a_module_selection(self):
        other = self.home / 'other' / 'child'
        other.mkdir(parents=True)
        (other / 'payment.go').touch()
        (self.project / 'jump').symlink_to(other.parent, target_is_directory=True)
        self.query('--project', self.project / 'jump/child', '--task', 'payment', status='UNVERIFIED')

    def test_specific_problems_do_not_inherit_unrelated_word_senses(self):
        self.query('--task', 'order a list alphabetically', status='NO_REFERENCE')
        self.query('--task', 'sort names in alphabetical order', status='NO_REFERENCE')
        self.query('--stack', 'python', '--topic', 'unknown-order-example', status='NO_REFERENCE')
        for task, unwanted in [('电商订单结算', 'stream-message-order'), ('CSV', 'telemetry-export-error'),
                               ('订阅续费', 'interceptor-subscription'), ('分块检索 RAG', 'stop-streaming')]:
            with self.subTest(task=task):
                cards = self.query('--task', task)['references']
                self.assertNotIn(unwanted, [c['topic'] for c in cards])
                for c in cards:
                    self.assertTrue(all(c[k] for k in ('why', 'source', 'avoid', 'ask', 'probe')))

    def test_named_reference_and_problem_outweigh_stack_only(self):
        for task, repo in [('RAG 文档分段重叠和来源页码', 'deepset-ai/haystack'),
                           ('CSV export: final write', 'golang/go'),
                           ('折扣门槛与订单结算', 'saleor/saleor'),
                           ('Stripe 支付重试和重复扣款', 'stripe/stripe-python')]:
            with self.subTest(task=task):
                self.assertEqual(self.query('--task', task)['references'][0]['repo'].lower(), repo)

    def test_unrelated_writing_and_stack_only_are_not_design_questions(self):
        for task in ['翻译日志中的英文', '写一首关于缓存的诗', 'Polish the wording of the order status label']:
            with self.subTest(task=task):
                self.query('--project', self.project, '--task', task, status='NO_REFERENCE')
        self.query('--stack', 'react', status='NO_REFERENCE')
        self.assertTrue(self.query('--topic', 'order')['references'])

    def test_specific_actions_with_generic_words(self):
        for text, expected in [('SQLite 导入重复写入', 'transaction'), ('旧响应覆盖新数据', 'fetcher-generation'),
                               ('Pinia 嵌套 patch 后数组被覆盖', 'state'), ('布尔值不能当作整数', 'strict-types'),
                               ('支付通知验签', 'webhook-delivery'), ('相同业务判断的多个入口', 'architecture'),
                               ('进程重启恢复已编辑的草稿', 'restoration-defaults'),
                               ('CI 只跑了部分测试', 'setup-skips')]:
            with self.subTest(text=text):
                options = self.query('--task', text)['references']
                self.assertIn(expected, [r['topic'] for r in options])

    def test_mixed_order_change_retains_adjacent_unrelated_responsibility(self):
        cards = self.query('--stack', 'kotlin', '--task', '会员优惠门槛调整，预览和订单结算的折扣不一致')['references']
        self.assertTrue(any(c['family'] == 'business' for c in cards))
        self.assertIn('architecture.md', str(self.query('--task', '解耦同一业务判断的多个入口')))

    def test_catalog_advice_cannot_change_the_same_version_audit(self):
        import shutil
        copy = self.home / 'installed'
        shutil.copytree(SKILL, copy)
        before = self.home / 'before'
        before.mkdir()

        def audit():
            proc = subprocess.run([sys.executable, '-IB', copy / 'pr/review.py', self.project,
                                   '--before', before, '--json'], capture_output=True, cwd=self.home, timeout=15)
            self.assertEqual(proc.returncode, 2)
            return json.loads(proc.stdout)

        first = audit()
        (copy / 'references/practices/web.json').write_text('broken')
        second = audit()
        for key in ('build', 'subject', 'findings', 'assessment', 'authorized'):
            self.assertEqual(first[key], second[key])
        proc = subprocess.run([sys.executable, '-IB', copy / 'scripts/experience.py', '--task', 'queue'],
                              cwd=self.project, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)['status'], 'UNVERIFIED')
