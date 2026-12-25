"""Rebuild a local candidate from a separately reviewed and pinned text inventory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'skills/quality-first/scripts'))
from outbound_files import path_rules, safe_name  # noqa: E402
from boundary import require, unique  # noqa: E402
from qf_version import RELEASE  # noqa: E402

SKILL = 'skills/quality-first/'
REQUIRED = {'LICENSE', '.github/workflows/quality.yml', 'cases.txt', 'verify.py',
            SKILL + 'SKILL.md', SKILL + 'pr/review.py'}
VERSION = SKILL + 'scripts/qf_version.py'
# Required distribution, not a glob over the checkout. The generic unversioned
# archive API remains independent of the currently installed release.
RUNTIME = {SKILL + folder + '/' + name for folder, names in {
    'adapters': 'README.md',
    'references/foundation': 'index.md',
    'references/guardrails': 'index.md',
    'references/acceptance': 'index.md',
    'references/learning': 'index.md risks.json',
    'examples': 'migration.py rollback.py',
    'pr': '''advisor.py architecture.py assertions.py assess.py behavior.py brief.py capacity.py causal.py contract.py
             coordination.py database.py evidence.py explore.py frontend.py github.py go_facts.go golang.py
             impact.py inspection_facts.py inspection_scope.py integrity.py interleave.py isolation.py
              journey.py merge.py navigation.py node_checks.py standard.py
             outcomes.py python_facts.py relations.py report.py repository.py resources.py review.py scope08.py
             siteproof.py source_privacy.py stacks.py symbols.py testguard.py web_facts.cjs''',
    'scripts': '''android_results.py android_run.py benchmark.py benchmark_delta.py benchmark_match.py
                  benchmark_proof.py benchmark_rules.py benchmark_watch.py boundary.py check.py delivery.py
                  delivery_git.py discover.py discover_keys.py experience.py imports.py lifecycle_guard.py
                  memory.py memory_cases.py memory_guard.py memory_learning.py memory_notes.py memory_run.py
                  memory_store.py native_results.py native_run.py node_reach.py outbound.py outbound_files.py
                  outbound_git.py practice_analogy.py practice_audit.py practice_catalog.py practice_match.py practice_terms.py
                  drift.py evolution.py privacy.py project_profile.py
                  proof_contract.py prove.py qf_version.py reconcile.py surface.py surface_plan.py surface_run.py
                  gateway.py risk_profile.py verdict.py web_probe.cjs writers.py''',
    'references': '''QUALITY.md PROJECT-NOTES.md acceptance.md android.md architecture.md baseline.md behavior.md benchmarks.json business.md
                     capacity.md catalog.md challenge.md discovery.md engineering.md experience.md governance.md
                     inspection.md learning.md memory.md native.md navigation.json offline.md pr.md privacy.md proof.md
                     reconcile.md release.md route.md stacks.md surfaces.md system.md transfer.md''',
    'references/practices': '''originals.json vocabulary.json evidence.json foundations.json web.json
                                services.json platform.json business.json clients.json storage.json languages.json
                                design.json workflows.json synonyms.json''',
}.items() for name in names.split()}
TEXT = {'.py', '.go', '.md', '.cjs', '.js', '.html', '.json', '.txt', '.yml', '.yaml'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def _read(root, names):
    require(0 < len(names) <= 4000 and REQUIRED.issubset(names))
    seen, source, data = set(), {}, {}
    total = 0
    for name in sorted(names):
        require(isinstance(name, str) and not path_rules(name))
        key = safe_name(name)
        require(key not in seen and name not in {SKILL + 'LICENSE'} and not Path(name).is_absolute())
        require(Path(name).suffix in TEXT or name in {'LICENSE', '.gitignore'})
        seen.add(key)
        path = root / name
        require(path.resolve() == path)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 2 * 1024**2)
            total += info.st_size
            require(total <= 32 * 1024**2)
            content = stream.read(info.st_size + 1)
            require(len(content) == info.st_size and chr(0) not in content.decode('utf-8'))
        source[name] = dict(sha256=sha(content), bytes=len(content), mode=stat.S_IMODE(info.st_mode))
        data[name] = content
    return source, data


def snapshot(root, names):
    return _read(root.resolve(strict=True), names)[0]


def _archive(path, rows):
    with ZipFile(path, 'x') as archive:
        for name, (content, mode) in sorted(rows.items()):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            # The outbound verifier rebuilds canonical ZipInfo headers. Keep initial
            # modes in the external inventory; never silently drop an executable bit.
            require(not mode & 0o7111)
            archive.writestr(info, content, compress_type=ZIP_DEFLATED)
    with ZipFile(path) as archive:
        require(archive.namelist() == sorted(rows))
        for entry in archive.infolist():
            content, mode = rows[entry.filename]
            require(archive.read(entry) == content and entry.external_attr >> 16 == 0o600)
    return sha(path.read_bytes())


def _release(files):
    # The generic archive API also accepts unversioned snapshots. Never stamp
    # a partial or older skill with the version of the process packaging it.
    if VERSION not in files and b'qf_version' not in files[SKILL + 'pr/review.py']:
        return 'unversioned'
    require(RUNTIME.issubset(files))
    require(files[VERSION] == (ROOT / VERSION).read_bytes())
    return RELEASE


def pack(root, pin, destination):
    require(isinstance(pin, dict))
    source, files = _read(root.resolve(strict=True), list(pin))
    require(canonical(source) == canonical(pin))
    release = _release(files)
    build = sha(canonical(source))
    # The manifest is written last: partial outputs are not candidates.
    destination = destination.absolute()
    require(destination == destination.resolve())
    destination.mkdir(mode=0o700)
    packages = {}
    for kind in ('source', 'skill'):
        rows = {}
        for name, raw in files.items():
            if kind == 'skill' and name != 'LICENSE' and not name.startswith(SKILL):
                continue
            local = name.removeprefix(SKILL) if kind == 'skill' else name
            rows['quality-first/' + local] = raw, pin[name]['mode']
        package = f'Quality-First-{kind}-{release}-{build[:12]}.zip'
        packages[package] = _archive(destination / package, rows)
    result = dict(release=release, source=source, build=build, packages=packages,
                  authorized=False, complete=False, profile='reviewed-text-only')
    with (destination / 'manifest.json').open('xb') as f:
        f.write(canonical(result))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('sha256')
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    if args.inventory.is_symlink() or not args.inventory.is_file() or args.inventory.stat().st_size > 2**21:
        sys.exit('Invalid inventory')
    raw = args.inventory.read_bytes()
    if sha(raw) != args.sha256:
        sys.exit('Stale inventory')
    inventory = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(inventory, dict) and RUNTIME.issubset(inventory))
    result = pack(ROOT, inventory, args.destination)
    print(result['build'])
