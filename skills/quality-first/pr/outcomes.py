"""Keep project execution, static leads and observed business outcomes on separate axes."""
import ast
from collections import defaultdict
import hashlib
from pathlib import PurePosixPath

import integrity
import scope08
from stacks import language


PRIVACY = {'SENSITIVE_CONTENT', 'SENSITIVE_PATH', 'SOURCE_REFERENCE', 'SENSITIVE_REMOVED', 'OPAQUE_CHANGE',
           'UNSAFE_SNAPSHOT'}
BUSINESS = {'RECONCILE_VIOLATION', 'CLAIMS_UNVERIFIED', 'SITE_NOT_PROVEN', 'SCOPE_REQUIRED',
            'RULE_VIOLATION', 'RULE_UNVERIFIED', 'BEHAVIOR_STALE', 'INVALID_BEHAVIOR', 'UNMAPPED_BEHAVIOR',
            'BEHAVIOR_SCOPE_UNRESOLVED', 'BASIS_UNVERIFIED', 'INVALID_SCOPE', 'STALE_SCOPE_PLAN',
            'ISOLATED_ONLY', 'INVALID_ISOLATION', 'ISOLATION_UNTRUSTED', 'ISOLATION_STALE',
            'ISOLATION_ENVIRONMENT', 'ISOLATION_DEPENDENCY', 'ISOLATION_BOUNDARY'}
EXECUTION = {'NO_EXECUTION', 'RUN_NOT_PINNED', 'BASELINE_FAILURE', 'HEAD_FAILURE', 'INTEGRATION_REGRESSION',
             'REPEAT_FAILURE', 'INCOMPLETE_RUN', 'ENTRY_NOT_OBSERVED', 'PROJECT_BLIND_SPOT'}


def _returned_calls(data):
    """Local flow hint only. A discarded result may be an intentional refactor."""
    try:
        tree = ast.parse(data.decode('utf-8-sig'))
    except (SyntaxError, ValueError, RecursionError):
        return {}
    found = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        aliases = {}
        for stmt in fn.body:
            if isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        aliases[target.id] = stmt.value
            if isinstance(stmt, ast.Return):
                value = stmt.value
                if isinstance(value, ast.Name):
                    value = aliases.get(value.id, value)
                if isinstance(value, ast.Call):
                    found[fn.name, ast.dump(value.func)] = stmt.lineno
    return found


def _statements(data):
    try:
        lines = data.decode('utf-8-sig').splitlines()
        if len(lines) > 20000:
            return {}
        sites = defaultdict(list)
        for node in ast.walk(ast.parse(data.decode('utf-8-sig'))):
            if isinstance(node, (ast.If, ast.While)):
                sites[node.lineno].append(ast.dump(node.test))
            elif isinstance(node, (ast.Return, ast.Assign, ast.Expr, ast.Raise, ast.AugAssign, ast.AnnAssign)):
                sites[node.lineno].append(ast.dump(node))
        return sites
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        return {}


def _changes(before, after):
    old = _statements(before)
    return [n for n, text in _statements(after).items() if old.get(n) != text]


def _reach(path, runs, lines):
    observed, reached = [], []
    suite = path.endswith(('.js', '.mjs', '.cjs'))
    changed = set(lines)
    by_phase = {'merged': set(), 'repeat': set()}
    for run in runs:
        if run['phase'] not in ('merged', 'repeat'):
            continue
        trace = run.get('execution', {})
        if trace.get('state') != 'observed' or (suite and 'suite' not in trace['cases']):
            continue
        observed.append(run['phase'])
        for name, files in trace['cases'].items():
            hits = files.get(path, [])
            if hits:
                sites = changed.intersection(hits)
                by_phase[run['phase']].update(sites)
                label = 'suite' if suite else 'case-' + hashlib.sha256(name.encode()).hexdigest()[:12]
                reached.append(dict(phase=run['phase'], test=label,
                                    lines=len(hits), changed=sorted(sites)[:32]))
    missing = sorted(changed - (by_phase['merged'] & by_phase['repeat']))
    if len(observed) != 2 or not (suite or path.endswith('.py')):
        return 'unknown', reached, None
    if not reached:
        return 'not-observed', [], missing
    if len({row['phase'] for row in reached}) != 2:
        return 'partial', reached, missing
    if suite:
        return 'suite-observed', reached, None
    if missing:
        return ('partial' if any(by_phase.values()) else 'file-only'), reached, missing
    return 'line-observed' if lines else 'file-observed', reached, missing


def obligations(result, pair):
    rows = result.get('business', {}).get('rules', [])
    links = defaultdict(list)
    for rule in rows:
        # Mapping a file is not proof. Only the independent entry or the
        # distinguished intervention carries direct evidence for this rule.
        for path in {rule['intervention'], rule['entry']}:
            links[path].append(rule)
    items = []
    tests = set()
    timing = set(result.get('timingLeads', []))
    priorities = ('change', 'runtime', 'contract', 'import', 'state', 'inferred')
    evidence = defaultdict(set)
    for link in result.get('impactLinks', []):
        evidence[link['consumer']].add(link['kind'])
    for link in result.get('runtimeLinks', []):
        if link['kind'] != 'import' and link['source'] in result['changed']:
            evidence[link['consumer']].add('runtime')
    for path in sorted(set(result['affected']) | links.keys()):
        versions = [tree[path] for tree in (pair.get('before'), pair.get('after')) if tree and path in tree]
        if path not in links and (not language(path) or versions and all(
                integrity.business_exempt(PurePosixPath(path), raw) for raw in versions)):
            continue
        lines = []
        if path in result['changed'] and path.endswith('.py') and pair.get('after'):
            old, new = pair['before'].get(path, b''), pair['after'].get(path, b'')
            lines = _changes(old, new)
            if new:
                prior = _returned_calls(old)
                lost = prior.keys() - _returned_calls(new).keys()
                if lost:
                    result['findings'].append(dict(code='RESULT_BYPASS', path=path, level='warn',
                                                   line=min(prior[k] for k in lost), snapshot='base'))
        reach, observations, missing = _reach(path, result['runs'], lines)
        related = links.get(path, [])
        states = {r['state'] for r in related}
        state = 'violated' if 'violated' in states else 'verified' if states == {'verified'} else 'unknown'
        if reach in {'not-observed', 'partial', 'file-only'}:
            tests.add(path)
        probes = ['distinguish-sources', 'observe-consumer', 'neighbor', 'rejection']
        if path in timing:
            probes.extend(['object-trace', 'shared-and-separate', 'reverse-completion', 'late-failure'])
        if 'runtime' in evidence[path]:
            probes.extend(['minimal-package', 'optional-dependency-failure'])
        if path in result['changed']:
            evidence[path].add('change')
        basis = next((k for k in priorities if k in evidence[path]), 'inferred')
        if path not in result['changed']:
            probes.append('old-consumer')
        if reach in ('file-only', 'not-observed', 'partial'):
            probes.append('exercise-changed-path')
        items.append(dict(path=path, stack=language(path), state=state, probes=probes, linkBasis=basis,
                          rules=[r['id'] for r in related],
                          role='change' if path in result['changed'] else 'consumer', projectReach=reach,
                          changedSites=sorted(lines)[:32], missingSites=missing[:32] if missing is not None else None,
                          sitesTruncated=len(lines) > 32, hitsTruncated=len(observations) > 32,
                          testCount=len({x['test'] for x in observations} - {'suite'}), hits=observations[:32]))
    result['obligations'] = sorted(items, key=lambda item: priorities.index(item['linkBasis']))
    if tests:
        result['findings'].append(dict(level='warn', code='ENTRY_NOT_OBSERVED', related=sorted(tests)[:20]))
    if rows:
        unmapped = [i['path'] for i in items if not i['rules']]
        if unmapped:
            result['findings'].append(dict(level='gap', code='UNMAPPED_BEHAVIOR', related=unmapped[:20]))


def _integration(result, stale):
    if result.get('scope') != 'git':
        return dict(state='not-applicable', tree=None)
    state = result['assessment']['execution']
    if stale:
        state = 'stale'
    elif any(f['code'] == 'INTEGRATION_REGRESSION' for f in result['findings']):
        state = 'regression'
    elif not result.get('tree'):
        state = 'unavailable'
    return dict(state=state, tree=result.get('tree'))


def _behaviors(result, evidence, stale):
    # Never join by list order: the independent plan can reorder rules or omit one.
    ids = result.pop('_behaviorIds', {})
    rules = {row['id']: row for row in evidence}
    scope = result.get('scopeAssessment', {})
    isolated = {item['behaviorId']: item for item in result.get('isolated', [])}
    reasons = {f['code'] for f in result['findings']}
    blind = {f['rule'] for f in result['findings'] if f['code'] == 'PROJECT_BLIND_SPOT' and 'rule' in f}
    violations = {f['rule'] for f in result['findings'] if f['code'] == 'RULE_VIOLATION' and 'rule' in f}
    rows = []
    for key in dict.fromkeys([*rules, *ids]):
        rule = rules.get(key, {})
        name = ids.get(key)
        local = isolated.get(name, {})
        observed = rule.get('state', 'unknown')
        state = 'unresolved'
        gaps = list(rule.get('gaps', []))
        if stale:
            gaps.extend(sorted(reasons & {'BEHAVIOR_STALE', 'STALE_SCOPE_PLAN', 'SUBJECT_CHANGED'}))
            if 'STALE' not in gaps:
                gaps.append('STALE')
        elif observed == 'violated' or name in scope.get('violated', []):
            state = 'violated'
        elif name in scope.get('verified', []) and observed == 'verified':
            state = 'verified'
        elif observed == 'verified' and not scope:
            state = 'scenario-only'
        elif 'BASIS_UNVERIFIED' in reasons:
            gaps.append('BASIS_UNVERIFIED')
        elif scope and not gaps:
            gaps.append('BEHAVIOR_SCOPE_UNRESOLVED')
        gaps.extend(local.get('blockedBy', []))
        if local and 'ISOLATED_ONLY' in reasons:
            gaps.append('ISOLATED_ONLY')
        challenge = rule.get('projectChallenge', {}).get('state', 'not-run')
        if stale and challenge != 'not-run':
            challenge = 'stale'
        if not stale and key in blind:
            gaps.append('PROJECT_BLIND_SPOT')
        rows.append(dict(behaviorId=name, rule=key, basis=rule.get('basis'), source=rule.get('source'),
                         state=state, historicalState='violated' if stale and key in violations else None,
                         supplemental=observed, projectChallenge=challenge,
                         observedRounds=[] if stale else [r['phase'] for r in rule.get('rounds', []) if r.get('complete')],
                         differenceCount=rule.get('differenceCount', 0), gaps=list(dict.fromkeys(gaps))))
    return rows


def finish(result, path):
    for run in result['runs']:
        run['tracing'] = run.pop('execution', {}).get('state', 'unavailable')
    privacy, engineering = set(), set()
    stale = False
    for item in result['findings']:
        code = item['code']
        stale |= item['level'] == 'stale'
        if code in PRIVACY:
            item['domain'] = 'privacy'
            privacy.add(item['level'])
        elif code in BUSINESS:
            item['domain'] = 'behavior'
        elif code in EXECUTION:
            item['domain'] = 'project-tests'
        else:
            item['domain'] = 'engineering'
            engineering.add(item['level'])
    evidence = result.get('business', {}).get('rules', [])
    scope08.redact(result, path, stale)
    by_stack = defaultdict(set)
    for item in result.get('obligations', []):
        if stale:
            item['state'] = 'unknown'
        item['path'] = path(item['path'])
        by_stack[item['stack']].update(item['rules'])
    for row in evidence:
        row['entry'] = path(row['entry'])
        row['intervention'] = path(row['intervention'])
        row['covers'] = [path(p) for p in row['covers']]
        if stale:
            row['state'] = 'unknown'
            row['gaps'].append('STALE')
    exercised = {row['id'] for row in evidence if row['state'] != 'unknown'}
    for task in result.get('reviewTasks', []):
        ids = by_stack.get(task['stack'], set()) & exercised
        if ids:
            task.update(state='evidence-linked', rules=sorted(ids))
    business = 'unknown'
    if any(row['state'] == 'violated' for row in evidence):
        business = 'violated'
    elif evidence and all(row['state'] == 'verified' for row in evidence) and not any(
            item['state'] != 'verified' for item in result['obligations']):
        business = 'verified'
    if business == 'verified' and result.get('scopeAssessment', {}).get('overall') == 'unresolved':
        business = 'unknown'
    runs = result['runs']
    execution = 'not-run'
    if runs:
        execution = 'inventory-matched' if not stale and len(runs) == 4 and all(r['status'] == 'MATCH' for r in runs) else (
            'failed' if any(r['status'] == 'BLOCK' for r in runs) else 'unknown')
    verification = result.get('reconciliation')
    claims = 'unresolved' if verification or any(f['code'] == 'CLAIMS_UNVERIFIED' for f in result['findings']) else 'not-checked'
    if verification and not stale:
        if verification.get('confirmed'):
            claims = 'matched'
        if verification['status'] == 'BLOCK':
            business = 'violated'
        elif not verification.get('confirmed') and business == 'verified':
            business = 'unknown'
    if verification and stale:
        verification.update(confirmed=False, status='STALE')
    coverage = 'unresolved'
    if not stale and business == 'violated':
        coverage = 'violated'
    elif not stale and business == 'verified':
        coverage = 'scope-verified' if result.get('scopeAssessment', {}).get('overall') == 'verified' else 'scenario-only'
    result['assessment'] = dict(business=business, execution=execution, coverage=coverage, claims=claims,
                                privacy='blocked' if 'block' in privacy else 'unknown' if 'gap' in privacy else
                                'references' if privacy else 'no-signal' if result.get('tree') else 'unknown',
                                engineering='blocked' if 'block' in engineering else 'unknown' if stale or
                                'gap' in engineering else 'no-block', outbound='not-checked')
    result['acceptance'] = dict(integration=_integration(result, stale), behaviors=_behaviors(result, evidence, stale))
