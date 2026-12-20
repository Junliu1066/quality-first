"""Bind fresh observations to their checker and source scope."""
import hashlib
import json
from pathlib import Path
import sys

import check
from memory_store import notebook, require, rows, safe_text
from memory_cases import observe
from memory_guard import guard

HERE = Path(__file__).resolve().parent


def run(args, root):
    source = args.source.resolve(strict=True)
    require(source.is_relative_to(root) and not args.source.is_symlink(), 'Source outside project')
    paths = [args.policy, args.trusted_adapter]
    for path in paths:
        require(path.is_file() and not path.is_symlink(), 'Expected regular external files')
    def harness_id():
        files = paths + sorted(HERE.glob('*.py'))
        return hashlib.sha256(sys.version.encode() + b''.join(
            hashlib.sha256(bytes(p.resolve())).digest() + hashlib.sha256(p.read_bytes()).digest()
            for p in files)).hexdigest()
    harness = harness_id()
    module = args.module + '/' + source.relative_to(root).as_posix()
    safe_text(module)
    policy, _ = check.boundary.load(args.policy)
    require(isinstance(policy, dict) and isinstance(policy.get('cases'), dict), 'Invalid policy')
    for group, names in policy['cases'].items():
        check.boundary.names(names)
        safe_text(group, *names)
    with notebook(root, False) as db:
        conflict = guard(db, module, harness, policy['cases'], root)
        if conflict:
            return 2, conflict
    code, result = check.check(source, *paths)
    safe_text(json.dumps(result, ensure_ascii=False))
    if code not in (0, 1):
        return code, result
    with notebook(root, True) as db:
        if harness != harness_id() or result['subject'] != check.fingerprint(source, *paths):
            return 3, {'status': 'STALE'}
        conflict = guard(db, module, harness, policy['cases'], root)
        if conflict:
            return 2, conflict
        changes, missing = observe(db, module, result, harness)
        unresolved = [r['topic'] for r in rows(db, module) if r['kind'] == 'test' and r['state'] in ('FAILED', 'REOPENED')]
    if code == 0 and (missing or unresolved):
        code = 2
    return code, {'status': ('UNVERIFIED' if code == 2 else result['status']), 'check': result,
                  'events': changes, 'missingHistoricalCases': missing, 'unresolved': unresolved}
