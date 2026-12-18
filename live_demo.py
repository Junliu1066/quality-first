"""Opt-in browser integration test on disposable loopback data, not an Android test."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / 'skills/quality-first/scripts'
SAMPLE = ROOT / 'examples/live'
sys.path.insert(0, str(SAMPLE))
from harness import serve  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Independent contract; neither the server nor the browser receives these values.
STEPS = {
    'activate': (1800, 600, 0, 1), 'swap': (1800, 600, 0, 2),
    'cancel': (1800, 600, 0, 2), 'save': (1800, 600, 1, 2),
    'repeat': (1800, 600, 1, 2), 'restart': (1800, 600, 1, 2),
    'switch': (1700, 300, 0, 1), 'return': (1800, 600, 1, 2),
    'tomorrow': (2100, 0, 1, 1), 'unplanned': (None, 0, 1, 1),
}
REQUIRED = {f'{step}.{key}': value for step, values in STEPS.items()
            for key, value in zip(('target', 'intake', 'cards', 'meal'), values, strict=True)}
SCENARIOS = {'baseline': set(), 'ui': {'frontend', 'integration'}, 'invisible': {'frontend', 'integration'},
             'storage': {'backend', 'integration'}, 'wire': {'integration'}, 'restored': set()}


def run(root, scenario):
    driver = SAMPLE / 'collect.py'
    witness = SAMPLE / 'witness.py'
    with serve(root, scenario, SCRIPTS / 'web_probe.cjs') as (front, back, env):
        plan = root / 'plan.json'
        plan.write_text(json.dumps(dict(platform='web', adapter=sha(driver), witness=sha(witness),
                                      builds=dict(frontend=sha(front), backend=sha(back)),
                                      features={'home': ['target'], 'coach': ['target']},
                                      changed=['home'], checks=REQUIRED)))
        proc = subprocess.run([sys.executable, '-IB', SCRIPTS / 'surface.py', plan, driver, front,
                               back, '--plan-sha256', sha(plan), '--witness', witness],
                              capture_output=True, env=env, timeout=120)
    report = json.loads(proc.stdout)
    wanted = SCENARIOS[scenario]
    if set(report.get('layers', {})) != {'frontend', 'backend', 'integration'}:
        raise ValueError(report.get('reason', 'incomplete live report'))
    for layer, result in report['layers'].items():
        if result['status'] != ('BLOCK' if layer in wanted else 'MATCH'):
            raise ValueError((scenario, layer, result['status'], result.get('reason'), result.get('failed', [])[:2]))
        for key, digest in [('raw', 'sha256'), ('independentRaw', 'independentSha256')]:
            if hashlib.sha256(base64.b64decode(result[key], validate=True)).hexdigest() != result[digest]:
                raise ValueError('captured bytes differ from receipt')
    if proc.returncode != int(bool(wanted)) or report['authorized'] is not False:
        raise ValueError('unexpected exit or approval')
    if wanted:
        failure = report['layers']['integration']['failed']
        if scenario in ('ui', 'invisible') and failure != [dict(source='visible', case='home', check='restart.target',
                                                expected=1800, actual=None)]:
            raise ValueError('wrong missing-page diagnosis')
        if scenario == 'storage' and not any(f['source'] == 'storage' and f['check'] == 'save.intake'
                                              and f['actual'] == 700 for f in failure):
            raise ValueError('unexpected database diagnosis')
        if scenario == 'wire' and not any(f['source'] == 'response' and f['check'] == 'swap.target'
                                          and f['actual'] == 0 for f in failure):
            raise ValueError('unexpected response diagnosis')
    print(scenario, report['status'], {k: v['status'] for k, v in report['layers'].items()}, flush=True)
    return dict(report, exitCode=proc.returncode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='New, private output directory for synthetic evidence')
    destination = parser.parse_args().output
    if destination:
        destination.mkdir(mode=0o700)
    for label in SCENARIOS:
        with TemporaryDirectory() as path:
            report = run(Path(path), label)
            if destination:
                (destination / (label + '.json')).write_text(json.dumps(report, indent=2))
                raw = destination / label
                raw.mkdir(mode=0o700)
                for artifact in Path(path).iterdir():
                    if artifact.suffix in {'.jsonl', '.browser', '.db', '.html', '.py', '.json'}:
                        shutil.copyfile(artifact, raw / artifact.name)
                if label in ('ui', 'restored'):
                    (destination / (label + '.png')).write_bytes((Path(path) / 'restart.png').read_bytes())
    if destination:
        files = [p for p in sorted(destination.rglob('*')) if p.is_file()]
        manifest = ''.join(f'{sha(p)}  {p.relative_to(destination)}\n' for p in files)
        (destination / 'SHA256SUMS').write_text(manifest)
