"""Run an independently specified native inventory on reviewed, isolated inputs only."""
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

from contract import relative
from native_run import collect
from outbound_files import path_rules
import source_privacy


def unsafe(path, data):
    # Static findings cover changes; execution materializes the entire snapshot,
    # including old, unchanged, and head-only files. Never trust cached bytecode.
    if path_rules(path) or path.casefold().endswith(('.pyc', '.pyo')) or b'\0' in data:
        return True
    try:
        return any(f['level'] == 'block' for f in source_privacy.analyze_execution(path, None, data))
    except (UnicodeError, RecursionError, OverflowError):
        return True


def unsafe_snapshot(pair, managed, *, both=False):
    phases = ('before', 'headFiles', 'after') if managed else ('before', 'after') if both else ('after',)
    checked = set()
    for phase in phases:
        for path, data in pair[phase].items():
            if (path, data) not in checked and unsafe(path, data):
                return phase
            checked.add((path, data))
    return None


def measure(phase, files, executable, spec):
    result = dict(phase=phase, status='NEEDS_EVIDENCE', passed=0, failed=[], missing=0, skipped=0)
    record, execution = {}, dict(state='unavailable', cases={})
    result['execution'] = dict(state='unavailable', cases={})
    try:
        # A challenge can supply a new variant after the initial snapshot check.
        if any(path_rules(name) for name in files):
            raise ValueError('UNSAFE_SNAPSHOT')
        with tempfile.TemporaryDirectory(prefix='qf-check-') as folder:
            root = Path(folder).resolve()
            for name, data in files.items():
                relative(name)
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                with path.open('xb') as dest:
                    dest.write(data)
                path.chmod(0o755 if name in executable else 0o644)
            args = SimpleNamespace(project=root, managed=True, runner=spec['runner'], require=spec['required'])
            result['status'] = collect(args, record, execution=execution)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):
        # Invalid streams and changed snapshots are missing evidence, not business failures.
        result['status'] = 'NEEDS_EVIDENCE'
    cases = record.get('cases', {})
    result.update(passed=sum(status == 'pass' for status in cases.values()),
                  failed=sorted(k for k in spec['required'] if cases.get(k) == 'fail'),
                  skipped=sum(v in ('skip', 'todo') for v in cases.values()),
                  missing=len(set(spec['required']) - cases.keys()), extra=len(cases.keys() - set(spec['required'])),
                  exitCode=record.get('exitCode'), snapshot=record.get('before'),
                  stable=bool(record.get('before') and record.get('before') == record.get('after')))
    # Only expose traces for an exact inventory on the original project snapshot.
    if (result['status'] in ('MATCH', 'BLOCK') and not (result['missing'] or result['extra'] or result['skipped'])
            and result['exitCode'] == int(bool(result['failed']))
            and all(paths.keys() <= files.keys() for paths in execution['cases'].values())):
        result['execution'] = execution
    return result


def compare(pair, spec, result):
    # The third run can expose an interaction even if each branch passed independently.
    inputs = [('base', 'before'), ('head', 'headFiles'), ('merged', 'after'), ('repeat', 'after')]
    for phase, key in inputs:
        mode = 'merged' if phase == 'repeat' else phase
        # Each side keeps its own additional cases. Integration must carry both sets.
        groups = ('base', 'head', 'merged') if mode == 'merged' else (mode,)
        required = spec['required'] + [name for group in groups for name in spec.get(group + 'Extra', [])]
        entry = measure(phase, pair[key], pair['executables'][mode], dict(spec, required=required))
        result['runs'].append(entry)
        status = entry['status']
        if status == 'MATCH':
            continue
        if status == 'BLOCK':
            code = {'base': 'BASELINE_FAILURE', 'head': 'HEAD_FAILURE', 'merged': 'INTEGRATION_REGRESSION',
                    'repeat': 'REPEAT_FAILURE'}[phase]
            result['findings'].append(dict(code=code, level='block'))
        else:
            result['findings'].append(dict(code='INCOMPLETE_RUN', level='gap'))
        break
