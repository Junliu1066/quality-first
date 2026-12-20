"""Run an independently specified native inventory on reviewed, isolated inputs only."""
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

from contract import relative
from native_run import collect


def measure(phase, files, executable, spec):
    result = dict(phase=phase, status='NEEDS_EVIDENCE', passed=0, failed=[], missing=0, skipped=0)
    record = {}
    try:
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
            result['status'] = collect(args, record)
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
