"""Packaging and runnable contract checks. Behavioral pressure tests remain separate."""
import json
from pathlib import Path
import re
import sys
import unittest
from urllib.parse import urlsplit

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path.insert(0, str(SKILL / 'scripts'))
from proof_contract import validate  # noqa: E402


class SkillTest(unittest.TestCase):
    def test_authoring_trigger_and_risk_guides_ship_with_skill(self):
        content = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
        header, body = content.split('\n---\n', 1)
        self.assertLess(len(content.encode()), 14_000)
        self.assertTrue(header.startswith('---\nname: quality-first\ndescription: Use when '))
        self.assertLessEqual(len(header.split('description: ')[1]), 1024)
        self.assertIn('writing', header)
        for filename in ('engineering.md', 'proof.md', 'surfaces.md', 'native.md', 'architecture.md'):
            self.assertIn(f'(references/{filename})', body)
        self.assertTrue((SKILL / 'scripts/prove.py').is_file())

    def test_skill_links_resolve_without_the_source_repository(self):
        for path in SKILL.rglob('*.md'):
            for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', path.read_text(encoding='utf-8')):
                parts = urlsplit(link)
                if parts.scheme in ('http', 'https'):
                    continue
                target = (path.parent / parts.path).resolve() if parts.path else path
                self.assertTrue(target.is_relative_to(SKILL) and target.exists(), (path.name, link))

    def test_delivery_preflight_ships_with_rules_and_separate_consent(self):
        content = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
        header, body = content.split('\n---\n', 1)
        for term in ('测试数据', '版本', '同步'):
            self.assertIn(term, header)
        for item in ('privacy', 'release'):
            self.assertIn(f'(references/{item}.md)', body)
        for name in ('privacy', 'outbound', 'outbound_files', 'outbound_git', 'delivery', 'delivery_git'):
            self.assertTrue((SKILL / f'scripts/{name}.py').is_file())
        for term in ('0/0', '发版建议', '待同步', '授权', '暂存', '历史', '已安装'):
            self.assertIn(term, body)
        rules = (SKILL / 'references/privacy.md').read_text(encoding='utf-8')
        for token in ('Base64', '撤销', '清理', 'NO_MATCH', '--all-ancestors', '--expect',
                      'outbound.py files', 'outbound.py index', 'outbound.py history'):
            self.assertIn(token, rules)

    def test_acceptance_experience_cards_ship_with_sources_and_tripwires(self):
        content = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
        _, body = content.split('\n---\n', 1)
        self.assertIn('(references/acceptance.md)', body)
        guide = (SKILL / 'references/acceptance.md').read_text(encoding='utf-8')
        for card in ('验收-01', '验收-02', '验收-03', '验收-04', '验收-05', '验收-06'):
            self.assertIn(card, guide)
        for tripwire in ('CI 绿', '缓存 0/0', '只看最终值', 'Base64', '回滚', '相邻正常'):
            self.assertIn(tripwire, guide)
        for source in ('google.github.io/eng-practices', 'docs.github.com',
                       'martinfowler.com/articles/feature-toggles.html'):
            self.assertIn(source, guide)
        self.assertIn('不照搬', guide)

    def test_published_proof_example_has_a_usable_schema(self):
        guide = (SKILL / 'references/proof.md').read_text(encoding='utf-8')
        block = re.search(r'```json\n(.*?)\n```', guide, flags=re.S)
        self.assertIsNotNone(block)
        plan = json.loads(block[1])
        self.assertEqual(set(validate(plan)), {'retry', 'neighbor', 'denied'})
        self.assertEqual(plan['cases']['retry']['fault'], {'rows': 2, 'amountCents': 600})
