"""Fresh trusted observations against materialized snapshots. External isolation is mandatory."""
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import subprocess
import sys
import tempfile

from boundary import load, require, unique
import contract
import evidence
import integrity
import journey
import native_run
import siteproof


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def read(args, roots, tree, *, stale_names=None):
    if args.behavior is None:
        return None
    try:
        for item in (args.behavior, args.observer):
            path = item.resolve(strict=True)
            require(not item.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
            require(not any(path.is_relative_to(root) for root in roots))
        require(not args.behavior.samefile(args.observer))
        plan, stamp = load(args.behavior)
        journey.validate(plan)
        with args.observer.open('rb') as stream:
            observer = stream.read(1_048_577)
        require(0 < len(observer) <= 1_048_576)
    except (OSError, TypeError, ValueError, KeyError, RecursionError, OverflowError) as exc:
        raise ValueError('INVALID_BEHAVIOR') from exc
    if tree != plan['tree'] or _digest(observer) != plan['observer']:
        if stale_names is not None:
            stale_names(plan)
        raise ValueError('BEHAVIOR_STALE')
    return plan, stamp, observer


def _mutate(data, fault):
    # Only substitute an argument already present in the immediate function scope.
    tree = ast.parse(data.decode('utf-8-sig'))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    returns = [n for n in parent if isinstance(n, ast.Return) and n.lineno == fault['line']]
    require(len(returns) == 1)
    node = returns[0]
    owner = parent[node]
    while not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
        owner = parent[owner]
    args = owner.args
    require(fault['argument'] in {p.arg for p in args.posonlyargs + args.args + args.kwonlyargs})
    replacement = ast.Name(id=fault['argument'], ctx=ast.Load())
    require(node.value is not None and ast.dump(node.value) != ast.dump(replacement))
    # AST columns are bytes. Preserve comments, line numbers and untouched code.
    contents = data.removeprefix(b'\xef\xbb\xbf')
    lines = contents.splitlines(keepends=True)
    start, end = node.value.lineno - 1, node.value.end_lineno - 1
    require(start == end)
    line = lines[start]
    lines[start] = line[:node.value.col_offset] + replacement.id.encode() + line[node.value.end_col_offset:]
    mutation = data[:len(data) - len(contents)] + b''.join(lines)
    node.value = replacement
    require(ast.dump(ast.parse(mutation)) == ast.dump(tree))
    return mutation


def _variant(rule, pair):
    path = rule['fault']['path']
    current = pair['after'][path]
    if rule['fault']['op'] == 'baseline':
        replacement = pair['before'][path]
    else:
        replacement = _mutate(current, rule['fault'])
    require(replacement != current)
    return pair['after'] | {path: replacement}


def _unsafe(rule, pair):
    path = rule['fault']['path']
    if any(integrity.business_exempt(PurePosixPath(p), pair['after'][p])
           for p in (path, rule['entry'])):
        return True
    if rule['fault']['op'] == 'baseline' and path in pair['before']:
        return evidence.unsafe(path, pair['before'][path])
    return False


def _challenge(rule, pair, spec):
    """Can existing checks even notice the same isolated intervention? Not a cause verdict."""
    required = list(spec['required'])
    for group in ('baseExtra', 'headExtra', 'mergedExtra'):
        required.extend(spec.get(group, []))
    fault = rule['fault']
    test = evidence.measure('variant', _variant(rule, pair), pair['executables']['merged'],
                            dict(spec, required=required))
    trace = test['execution']
    state = 'unknown'
    if trace['state'] == 'observed' and spec['runner'] == 'node':
        # A suite can touch this module in setup. No claim about *which*
        # named assertion, changed line or branch noticed the intervention.
        touched = trace['cases'].get('suite', {}).get(fault['path'])
        if test['status'] == 'MATCH':
            state = 'suite-survived' if touched else 'not-observed'
        elif test['status'] == 'BLOCK' and touched and test['failed']:
            state = 'suite-failed-on-variant'
    elif trace['state'] == 'observed' and 'line' in fault:
        touched = {name for name, paths in trace['cases'].items() if fault['line'] in paths.get(fault['path'], [])}
        if test['status'] == 'MATCH':
            state = 'survived' if touched else 'not-observed'
        elif test['status'] == 'BLOCK' and touched.intersection(test['failed']):
            state = 'failed-on-variant'
    return dict(state=state, snapshot=test['snapshot'], inventory=test['status'], failed=len(test['failed']))


def _observe(observer, files, modes, entry, case, run, profile):
    # Input only: no expected values, control role, scenario name or fault description.
    steps = [dict(action=s['action'], input=s['input'], ticket=secrets.token_hex(16)) for s in case['steps']]
    with tempfile.TemporaryDirectory(prefix='qf-journey-') as tmp:
        home = Path(tmp).resolve()
        root = home / 'snapshot'
        root.mkdir()
        for name, data in files.items():
            contract.relative(name)
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open('xb') as stream:
                stream.write(data)
            dest.chmod(0o500 if name in modes else 0o400)
        runner = home / 'observe.py'
        runner.write_bytes(observer)
        request = dict(run=run, root=str(root), entry=entry, steps=steps)
        command = [sys.executable, '-ISB']
        if profile:
            command.append(Path(siteproof.__file__).resolve())
        proc = native_run.bounded_run([*command, runner], cwd=home, input=json.dumps(request).encode(),
                                      env=dict(PATH=os.defpath, HOME=str(home), TMPDIR=str(home)),
                                      max_bytes=2 * 1_048_576, timeout=15)
        require(proc.returncode == 0 and runner.read_bytes() == observer)
        snapshot, executable, _ = contract.directory(root)
        require(snapshot == files and executable == modes)
        data, calls = proc.stdout, []
        if profile:
            meta, data = data.split(b'\n', 1)
            calls = json.loads(meta)
        require(0 < len(data) <= 1_048_576)
        record = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
        delta, exact, steps = journey.compare(request, record, case, _digest(files[entry]))
        return delta, exact, steps, _digest(data), calls


def _run(rule, observer, pair, row, site):
    fault = rule['fault']['path']
    for phase in ('fault', 'candidate', 'repeat'):
        trace = dict(phase=phase, run=secrets.token_hex(16), observations=[])
        row['rounds'].append(trace)
        try:
            files = _variant(rule, pair) if phase == 'fault' else pair['after']
            if phase == 'fault':
                require(not evidence.unsafe(fault, files[fault]))
            trace['artifact'] = _digest(files[fault])
            exact, different = True, False
            witnessed = []
            for name, case in rule['cases'].items():
                run = secrets.token_hex(16)
                profile = bool(site and site['path'] == rule['entry'])
                delta, matched, steps, digest, calls = _observe(
                    observer, files, pair['executables']['merged'], rule['entry'], case, run, profile)
                if profile:
                    for index, step in enumerate(case['steps']):
                        invocation = calls[index] if index < len(calls) else None
                        witnessed.append(siteproof.supports(site, step, invocation, phase, rule['fault']))
                trace['observations'].append(dict(case=name, run=run, sha256=digest, steps=steps))
                exact &= matched
                different |= bool(delta)
                if phase != 'fault' and delta:
                    room = 512 - len(row['differences'])
                    row['differenceCount'] += len(delta)
                    row['differencesTruncated'] |= len(delta) > room
                    row['differences'].extend(dict(d, phase=phase, case=name, role=case['role']) for d in delta[:room])
                require(steps == len(case['steps']))
            trace['complete'] = True
            if site:
                trace['direct'] = bool(witnessed) and all(witnessed)
            if phase == 'fault':
                row['sensitivity'] = 'distinguished' if exact else 'wrong-fault' if different else 'survived'
        except (OSError, ValueError, KeyError, TypeError, SyntaxError, OverflowError, RuntimeError,
                subprocess.SubprocessError):
            trace['complete'] = False
            row['gaps'].append('OBSERVER_INCOMPLETE' if phase != 'fault' else 'FAULT_UNAVAILABLE')
            if phase != 'fault':
                break
    if row['differences']:
        row['state'] = 'violated'
    elif gap := journey.contrast_gap(rule):
        row['gaps'].append(gap)
    elif row['sensitivity'] == 'distinguished' and not row['gaps']:
        row['state'] = 'verified'
    elif not row['gaps']:
        row['gaps'].append('FAULT_NOT_DISTINGUISHED')


def assess(bundle, pair, result, execute, checks):
    if bundle is None:
        return
    plan, stamp, observer = bundle
    rows = []
    disputed = journey.conflicts(plan['rules'])
    result['business'] = dict(subject=result['subject'], plan=stamp, observer=plan['observer'], rules=rows)
    for rule in plan['rules']:
        row = {k: rule[k] for k in ('id', 'entry', 'basis', 'source', 'covers')}
        row.update(state='unknown', rounds=[], sensitivity='unknown', differences=[], gaps=[],
                   intervention=rule['fault']['path'], projectChallenge={'state': 'not-run'},
                   provenance='supplemental', differenceCount=0, differencesTruncated=False,
                   scope='source-selection' if 'selection' in rule else 'declared-scenarios')
        if plan['schema'] == 2:
            row['scope'] = 'physical-trace'
            row['probes'] = sorted({s['trace']['probe'] for c in rule['cases'].values() for s in c['steps']})
            row['observationWindows'] = sum(len(c['steps']) for c in rule['cases'].values())
        rows.append(row)
        if rule['source'] not in journey.CONFIRMED:
            row['gaps'].append('RULE_NOT_CONFIRMED')
        elif rule['id'] in disputed:
            row['gaps'].append('CONFLICTING_EXPECTATIONS')
        elif 'selection' in rule and journey.contrast_gap(rule):
            row['gaps'].append('SELECTION_UNPROVEN')
        elif rule['entry'] not in pair['after'] or not set(rule['covers']) <= pair['after'].keys():
            row['gaps'].append('PATH_UNAVAILABLE')
        elif _unsafe(rule, pair):
            row['gaps'].append('UNSAFE_CONTROL')
        elif not execute:
            row['gaps'].append('OBSERVATION_REQUIRED')
        else:
            site = result.get('_targets', {}).get(rule['id'])
            if site:
                path = site['path']
                site = dict(site, changed=siteproof.changed(site, pair['before'].get(path, b''), pair['after'][path]))
            _run(rule, observer, pair, row, site)
            challenge = checks and ((checks['runner'] == 'python' and rule['fault']['op'] == 'return-argument')
                                    or (checks['runner'] == 'node' and plan['schema'] == 2 and
                                        rule['fault']['path'].endswith(('.cjs', '.js', '.mjs'))))
            if (row['state'] == 'verified' and challenge and len(result['runs']) == 4
                    and all(r['status'] == 'MATCH' for r in result['runs'])):
                row['projectChallenge'] = _challenge(rule, pair, checks)
                if row['projectChallenge']['state'] in {'not-observed', 'survived', 'suite-survived'}:
                    result['findings'].append(dict(code='PROJECT_BLIND_SPOT', level='warn', rule=row['id']))
        if row['state'] != 'verified':
            failed = row['state'] == 'violated'
            result['findings'].append(dict(code='RULE_VIOLATION' if failed else 'RULE_UNVERIFIED',
                                           level='block' if failed else 'gap', rule=row['id']))
    result['business']['executed'] = any(row['rounds'] for row in rows)
