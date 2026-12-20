"""A local test for idempotency, authorization and account isolation. No real payments."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
PROVE = ROOT / 'skills/quality-first/scripts/prove.py'
OBSERVER = ROOT / 'examples/observe_order.py'
INSERT = ('INSERT INTO ledger SELECT :tenant, :request, :cents WHERE :member = 1')
ONCE = INSERT + (' AND NOT EXISTS (SELECT 1 FROM ledger '
                 'WHERE tenant = :tenant AND request = :request)')
CASES = {
    'retry': dict(role='target', input=dict(tenant='A', request='R', cents=300, attempts=2, member=True),
                  expect=dict(amountCents=300, rows=1, firstRows=1, foreignWrites=0),
                  fault=dict(amountCents=600, rows=2)),
    'neighbor': dict(role='neighbor', input=dict(tenant='B', request='R', cents=400, attempts=1, member=True),
                     expect=dict(rows=1, amountCents=400, firstRows=1, foreignWrites=0)),
    'denied': dict(role='negative', input=dict(tenant='A', request='D', cents=500, attempts=1, member=False),
                   expect=dict(rows=0, amountCents=0, firstRows=0, foreignWrites=0)),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(directory, fault_sql, candidate_sql):
    fault, candidate = directory / 'fault.sql', directory / 'candidate.sql'
    fault.write_text(fault_sql, encoding='utf-8')
    candidate.write_text(candidate_sql, encoding='utf-8')
    plan = directory / 'plan.json'
    # Self-contained exercise only. Real review plans must be pinned independently.
    plan.write_text(json.dumps(dict(rule='ORDER-1', observer=sha(OBSERVER), fault=sha(fault),
                                    candidate=sha(candidate), cases=CASES)), encoding='utf-8')
    proc = subprocess.run([sys.executable, '-IB', PROVE, plan, OBSERVER, fault, candidate,
                           '--managed', '--plan-sha256', sha(plan)], capture_output=True, timeout=100)
    return proc.returncode, json.loads(proc.stdout)


def demonstrate(label, fault, candidate, code, field=None):
    with tempfile.TemporaryDirectory() as tmp:
        actual, report = run(Path(tmp), fault, candidate)
    status = report['status']
    if actual != code or status != ('DISCRIMINATES', 'BLOCK', 'UNVERIFIED')[code] or report['authorized']:
        raise RuntimeError((label, actual, status))
    if code == 2:
        detail = report['reason']
        if detail != 'WRONG_FAULT':
            raise RuntimeError(detail)
    else:
        diff = report['runs'][code]['differences'][0]
        key = f"{diff['case']}.{diff['field']}"
        if key != field or not report['faultMatched']:
            raise RuntimeError((key, field))
        detail = f"{key if code else diff['field']}: {diff['expected']} -> {diff['actual']}"
    print(f'{label:12} {status:14} {detail}')


if __name__ == '__main__':
    demonstrate('retry', INSERT, ONCE, 0, 'retry.amountCents')
    demonstrate('wrong-role', INSERT, ONCE.replace(':member = 1', '1 = 1'), 1, 'denied.rows')
    demonstrate('cross-tenant', INSERT, ONCE.replace('tenant = :tenant AND ', ''), 1, 'neighbor.rows')
    demonstrate('unrelated', ONCE.replace(':cents', ':cents + 1'), ONCE, 2)
    demonstrate('equivalent', ONCE + '\n', ONCE, 2)
