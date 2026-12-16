"""Local preflight. Only run with a trusted harness in a disposable environment."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import boundary  # noqa: E402
import imports  # noqa: E402
import writers  # noqa: E402

GROUPS = ('lint', 'business', 'regression')


def fingerprint(root, policy, adapter):
    entries = []
    for path in sorted(root.iterdir()):
        boundary.require(not path.is_symlink() and path.is_file() and path.suffix == '.py')
        entries.append(('source/' + path.name, path))
    entries.extend([('policy', policy), ('adapter', adapter)])
    entries.extend((name, HERE / name) for name in ('check.py', 'boundary.py', 'imports.py', 'writers.py'))
    hashes = [(name, hashlib.sha256(path.read_bytes()).hexdigest()) for name, path in entries]
    data = json.dumps([sys.version, hashes]).encode()
    return hashlib.sha256(data).hexdigest()


def validate_cases(expected, output):
    actual = json.loads(output, object_pairs_hook=boundary.unique)
    boundary.require(isinstance(actual, dict) and set(actual) == set(expected))
    boundary.require(all(type(value) is bool for value in actual.values()))
    return [key for key in expected if not actual[key]]


def run_group(adapter, root, group, expected):
    proc = subprocess.run([sys.executable, '-ISB', str(adapter), group, str(root)],
                          cwd=adapter.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=30, check=False)
    boundary.require(proc.returncode == 0 and len(proc.stdout) <= 65536)
    return validate_cases(expected, proc.stdout)


def structure(root, policy, subject):
    graph = imports.extract(root)
    facts = dict(subject=subject, complete=True, graph=graph, writes={})
    findings = boundary.review(policy['architecture'], facts, subject)
    for item in policy['writers']:
        boundary.require(isinstance(item, dict) and set(item) == {'module', 'field', 'owner'})
        boundary.require(all(isinstance(value, str) for value in item.values()))
        module = item['module']
        boundary.require(module in graph)
        result = writers.scan((root / (module + '.py')).read_bytes(), item['field'], item['owner'])
        if result['status'] != 'NO_MATCH':
            findings.append({'module': module, 'writerCheck': result})
    return findings


def check(root, policy_path, adapter, expected=None):
    boundary.require(root.is_dir() and not root.is_symlink())
    root = root.resolve()
    for path in (adapter, policy_path, HERE):
        boundary.require(not path.resolve().is_relative_to(root))
    adapter, policy_path = adapter.resolve(), policy_path.resolve()
    subject = fingerprint(root, policy_path, adapter)
    if expected is not None and expected != subject:
        return 3, {'status': 'STALE', 'subject': subject}
    policy, _ = boundary.load(policy_path)
    boundary.require(isinstance(policy, dict) and set(policy) == {'architecture', 'writers', 'cases'})
    boundary.require(isinstance(policy['writers'], list))
    cases = policy['cases']
    boundary.require(isinstance(cases, dict) and set(cases) == set(GROUPS))
    for names in cases.values():
        boundary.names(names)
        boundary.require(names)
    findings = structure(root, policy, subject)
    groups = {}
    for group in GROUPS:
        failed = run_group(adapter, root, group, cases[group])
        groups[group] = {'tested': cases[group], 'failed': failed}
        if subject != fingerprint(root, policy_path, adapter):
            return 3, {'status': 'STALE', 'subject': subject}
    blocked = bool(findings or any(g['failed'] for g in groups.values()))
    return int(blocked), {'status': 'BLOCK' if blocked else 'LOCAL_PASS', 'subject': subject,
                          'findings': findings, 'groups': groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--policy', required=True, type=Path)
    parser.add_argument('--trusted-adapter', required=True, type=Path)
    parser.add_argument('--expect', help='previous fingerprint; matching inputs still rerun all tests')
    args = parser.parse_args()
    try:
        code, report = check(args.source, args.policy, args.trusted_adapter, args.expect)
    except (ValueError, OSError, SyntaxError, RecursionError, subprocess.TimeoutExpired) as exc:
        code, report = 2, {'status': 'UNVERIFIED', 'reason': type(exc).__name__,
                           'hint': 'Check source layout, policy, adapter exit and exact case names.'}
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())
