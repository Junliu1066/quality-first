"""Compare independent gateway observations to the project's pinned routing contract."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import names, require
from proof_contract import fields
from reconcile import decode, pinned

# Labels describe the synthetic experiment, not a universal fail-open policy.
SCENARIOS = {
    'provider': ('A 拒绝，B 已确认独立', 0, 1, 0),
    'tenant': ('租户 1 配置失效，租户 2 独立', 0, 1, 0),
    'shared': ('两条路由共享同一有效限制', 0, 0, 0),
    'unknown': ('尚未确认能否换路由，先核实', 0, 0, 0),
    'telemetry': ('可选统计超时，健康业务仍可执行', 1, 1, 0),
    'auth': ('授权无法确认，受保护入口不得放行', 0, 1, 0),
    'saturation': ('A 耗尽独立池，B 仍可完成', 0, 1, 0),
    'idle': ('无新请求，期限内值班方实收可执行通知', 0, 0, 1),
    'late': ('旧核实成功不得解除新拒绝', 0, 1, 0),
    'resume': ('核实成功后原会话完成新请求', 1, 1, 0),
    'lost_ack': ('A 已收但回执丢失，不重放或再次计费', 1, 1, 0),
}


def template():
    return {k: dict(target=a, neighbor=b, notices=n, billed=a+b, leakedSlots=0)
            for k, (_, a, b, n) in SCENARIOS.items()}


def audit(plan, evidence, subject):
    require(plan['subject'] == evidence['subject'] == subject and len(subject) == 64
            and all(c in '0123456789abcdef' for c in subject))
    names([plan['source'], evidence['source']])
    expected = plan['expected']
    require(expected.keys() == SCENARIOS.keys())
    runs = evidence['runs']
    require(isinstance(runs, list))
    issues, gaps = [], []
    if len(runs) != 2:
        gaps.append('ROUND_COUNT')
    try:
        names([row['initial'] for row in runs])
    except (TypeError, KeyError, ValueError):
        gaps.append('INDEPENDENT_ROUNDS')
    for number, row in enumerate(runs, 1):
        if not isinstance(row, dict) or not isinstance(row.get('observed'), dict):
            gaps.append(f'{number}:MISSING_RUN')
            continue
        observed = row['observed']
        if observed.keys() - SCENARIOS.keys():
            gaps.append('UNKNOWN_SCENARIO')
        for case, values in expected.items():
            fields(values)
            require(set(values) == {'target', 'neighbor', 'notices', 'billed', 'leakedSlots'})
            require(all(type(x) is int and x >= 0 for x in values.values()))
            actual = observed.get(case)
            if not isinstance(actual, dict) or actual.keys() != values.keys():
                gaps.append(f'{number}:{case}')
            if isinstance(actual, dict):
                for metric in values.keys() & actual.keys():
                    if type(actual[metric]) is not int or values[metric] != actual[metric]:
                        issues.append(f'{number}:{case}:{metric}')
    return dict(status='BLOCK' if issues else 'UNVERIFIED' if gaps else 'OBSERVED_MATCH',
                gaps=gaps, differences=sorted(issues), authorized=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--template', action='store_true')
    for field in ('plan', 'evidence', 'subject', 'plan-pin', 'evidence-pin'):
        parser.add_argument('--' + field)
    args = parser.parse_args()
    if args.template:
        print(json.dumps(dict(expected=template(), scenarios={k: v[0] for k, v in SCENARIOS.items()},
                              authorized=False), ensure_ascii=False))
        sys.exit(0)
    try:
        result = audit(decode(pinned(args.plan, args.plan_pin)),
                       decode(pinned(args.evidence, args.evidence_pin)), args.subject)
    except (KeyError, TypeError, ValueError, OSError, AttributeError, RecursionError):
        result = dict(status='UNVERIFIED', authorized=False, gaps=['BINDING_OR_INPUT'])
    print(json.dumps(result))
    sys.exit({'BLOCK': 1, 'UNVERIFIED': 2, 'OBSERVED_MATCH': 0}[result['status']])
