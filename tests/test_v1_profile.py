"""Only synthetic, temporary projects; nothing in them may run."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'))
try:
    import project_profile as profile
finally:
    sys.path.pop(0)


class ProjectProfile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'private-tenant'
        self.root.mkdir()

    def put(self, name, body=''):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')
        return path

    def test_empty_unknown_and_inaccessible_are_distinct(self):
        empty = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[], partial=False)
        self.put('README.md', 'React payment')
        self.assertEqual(profile.inspect_project(self.root), empty)
        self.assertEqual(profile.inspect_project(self.root / 'missing'), dict(empty, partial=True))

    def test_link_in_selected_ancestor_does_not_cross_the_boundary(self):
        outside = self.root.parent / 'other'
        (outside / 'module').mkdir(parents=True)
        (outside / 'module' / 'payment.go').touch()
        (self.root / 'alias').symlink_to(outside, target_is_directory=True)
        result = profile.inspect_project(self.root / 'alias' / 'module')
        self.assertTrue(result['partial'])
        self.assertFalse(result['languages'] or result['signals'])

    def test_mixed_project_and_selected_module_do_not_share_context(self):
        self.put('mobile/src/main/OrderScreen.kt')
        self.put('mobile/src/main/AndroidManifest.xml')
        self.put('web/Checkout.tsx')
        self.put('web/package.json', '{"dependencies":{"react":"18"}}')
        self.put('service/refunds/save.go')
        result = profile.inspect_project(self.root)
        self.assertEqual(result, dict(languages=['go', 'kotlin', 'typescript'], frameworks=['react'],
                                      platforms=['android', 'web'], stores=[],
                                      signals=['checkout', 'order', 'refund'], partial=False))
        self.assertEqual(profile.inspect_project(self.root / 'service'),
                         dict(languages=['go'], frameworks=[], platforms=[], stores=[],
                              signals=['refund'], partial=False))

    def test_mobile_build_metadata_not_source_text(self):
        self.put('app/build.gradle.kts', '''plugins { id("com.android.application") }
            implementation("androidx.room:room-runtime:2.6")
            implementation("androidx.compose.ui:ui:1.6")''')
        self.put('apple/Package.swift', 'let package = Package(name:"A", platforms: [.iOS(.v17)])')
        self.put('apple/PaymentView.swift', 'import unrelated')
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['kotlin', 'swift'], frameworks=['compose', 'room'],
                              platforms=['android', 'ios'], stores=['sqlite'],
                              signals=['payment'], partial=False))

    def test_desktop_web_and_database_dependency_names_only(self):
        self.put('package.json', json.dumps({'name': 'react', 'description': 'next postgres',
                 'scripts': {'build': 'redis'}, 'dependencies': {'vue': '3', 'better-sqlite3': '9'},
                 'devDependencies': {'electron': '30', 'typescript': '5'}}))
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['typescript'], frameworks=['electron', 'vue'],
                              platforms=['desktop', 'web'], stores=['sqlite'], signals=[], partial=False))

    def test_python_go_and_maven_manifests(self):
        self.put('pyproject.toml', '[project]\nname="django"\ndependencies=["FastAPI[standard]", "psycopg>=3"]')
        self.put('requirements.txt', 'SQLAlchemy>=2\nredis==5\n# flask\n')
        self.put('go.mod', 'module example.org/app\nrequire (\n github.com/gin-gonic/gin v1.8.0\n)')
        self.put('pom.xml', '''<project xmlns="http://maven.apache.org/POM/4.0.0"><dependencies>
              <dependency><groupId>org.springframework.boot</groupId>
              <artifactId>spring-boot-starter-web</artifactId></dependency>
              </dependencies></project>''')
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['go', 'java', 'python'],
                              frameworks=['fastapi', 'gin', 'spring-boot', 'sqlalchemy'],
                              platforms=[], stores=['postgres', 'redis'], signals=[], partial=False))

    def test_nonproduction_secrets_and_arbitrary_project_code_ignored(self):
        marker = self.root / 'executed'
        self.put('setup.py', f'open({str(marker)!r}, "w").close()')
        for path in ['.git/', 'node_modules/', 'vendor/', 'dist/', 'build/', '.env/', 'secrets/',
                     'tests/', '__tests__/', 'fixtures/', 'docs/']:
            self.put(path + 'Subscription.ts')
            self.put(path + 'package.json', '{"dependencies":{"react":"18"}}')
        for path in ['preorder.py', 'refund_test.py', 'test_payment.py', 'private-tenant.py', 'order.md']:
            self.put(path, 'import django')
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['python'], frameworks=[], platforms=[], stores=[],
                              signals=[], partial=False))
        self.assertFalse(marker.exists())

    def test_links_and_special_files_are_not_followed(self):
        outside = self.root.parent / 'outside'
        outside.mkdir()
        (outside / 'payment.go').touch()
        (outside / 'npm').write_text('{"dependencies":{"vue":"3"}}', encoding='utf-8')
        (self.root / 'package.json').symlink_to(outside / 'npm')
        (self.root / 'dir').symlink_to(outside, target_is_directory=True)
        os.mkfifo(self.root / 'requirements.txt')
        for root in [self.root, self.root / 'dir']:
            self.assertEqual(profile.inspect_project(root), dict(languages=[], frameworks=[],
                             platforms=[], stores=[], signals=[], partial=True))

    def test_malformed_or_ambiguous_manifest_does_not_erase_sibling(self):
        self.put('healthy/Order.java')
        for body in ['[', '[]', '{"dependencies":[]}', '{"dependencies":{"vue":true}}',
                     '{"dependencies":{"react":"18"},"dependencies":{"vue":"3"}}', '[' * 2000]:
            with self.subTest(body=body[:20]):
                self.put('package.json', body)
                self.assertEqual(profile.inspect_project(self.root),
                                 dict(languages=['java'], frameworks=[], platforms=[], stores=[],
                                      signals=['order'], partial=True))

    def test_permission_failure_does_not_hide_other_modules(self):
        self.put('package.json', '{"dependencies":{"react":"18"}}')
        self.put('good/main.go')
        original = os.open

        def denied(name, *args, **kwargs):
            if name == 'package.json':
                raise PermissionError('not-for-output')
            return original(name, *args, **kwargs)

        with patch.object(os, 'open', denied):
            self.assertEqual(profile.inspect_project(self.root), dict(languages=['go'], frameworks=[],
                             platforms=[], stores=[], signals=[], partial=True))

    def test_oversized_manifest_and_deep_tree_mark_incomplete(self):
        self.put('package.json', ' ' * 262144 + '{"dependencies":{"react":"18"}}')
        self.put('d/' * 40 + 'Payment.kt')
        self.assertEqual(profile.inspect_project(self.root), dict(languages=[], frameworks=[],
                         platforms=[], stores=[], signals=[], partial=True))

    def test_plural_names_cannot_inject_language_or_framework_labels(self):
        self.put('reacts/javas.py')
        self.put('OrderPlugins.py')
        self.put('Exports.py')
        self.put('websocket/chat.py')
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['python'], frameworks=[], platforms=[], stores=[],
                              signals=['chat', 'export', 'order', 'plugin', 'websocket'], partial=False))

    def test_rust_desktop_and_native_frameworks(self):
        self.put('src-tauri/Cargo.toml', '[dependencies]\ntauri = "2"\nrusqlite = "0.33"')
        self.put('pubspec.yaml', 'dependencies:\n  flutter:\n    sdk: flutter\n')
        self.put('Gemfile', 'source "https://example.invalid"\ngem "rails", "7"')
        self.put('composer.json', '{"require":{"laravel/framework":"^11"}}')
        self.assertEqual(profile.inspect_project(self.root),
                         dict(languages=['dart', 'php', 'ruby', 'rust'],
                              frameworks=['flutter', 'laravel', 'rails', 'tauri'],
                              platforms=['desktop'], stores=['sqlite'], signals=[], partial=False))

    def test_bad_encoding_and_xml_entities_are_not_trusted(self):
        self.put('pyproject.toml').write_bytes(b'\xff')
        self.put('pom.xml', '<!DOCTYPE project [<!ENTITY x "text">]><project/>')
        self.put('go.mod', 'not a module')
        self.put('requirements.txt', 'Django==4\n-r other.txt')
        self.assertEqual(profile.inspect_project(self.root), dict(languages=[], frameworks=[],
                         platforms=[], stores=[], signals=[], partial=True))

    def test_unterminated_comments_and_incomplete_declarations_do_not_supply_hints(self):
        self.put('build.gradle', '/*\nimplementation "androidx.room:room-runtime:2.6"')
        self.put('Package.swift', '/*\nplatforms: [.macOS(.v13)]')
        self.put('go.mod', 'module example.org/ok\nrequire (\ngithub.com/gin-gonic/gin\n)')
        self.assertEqual(profile.inspect_project(self.root), dict(languages=[], frameworks=[],
                         platforms=[], stores=[], signals=[], partial=True))

    def test_react_native_is_not_automatically_web(self):
        self.put('package.json', '{"dependencies":{"react-native":"0.7","react":"18"}}')
        self.assertEqual(profile.inspect_project(self.root), dict(languages=[],
                         frameworks=['react', 'react-native'], platforms=[], stores=[],
                         signals=[], partial=False))

    def test_global_manifest_budget_still_allows_filename_hints(self):
        self.put('one/package.json', '{}')
        self.put('two/package.json', '{}')
        self.put('main.kt')
        with patch.object(profile, '_MAX_MANIFESTS', 1):
            self.assertEqual(profile.inspect_project(self.root), dict(languages=['kotlin'], frameworks=[],
                             platforms=[], stores=[], signals=[], partial=True))

    def test_entry_budget_is_global_and_exact(self):
        self.put('one/main.go')
        with patch.object(profile, '_MAX_ENTRIES', 2):
            self.assertIs(profile.inspect_project(self.root)['partial'], False)
            self.put('other/main.go')
            self.assertIs(profile.inspect_project(self.root)['partial'], True)
