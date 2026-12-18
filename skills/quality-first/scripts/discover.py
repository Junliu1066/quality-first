"""Suggest shared-contract review scope without importing or executing the project."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import names, require  # noqa: E402
from discover_keys import SOURCES, keys  # noqa: E402
from surface_plan import expand  # noqa: E402

SKIP = {'node_modules', 'vendor', 'pods', 'build', 'dist', 'out', 'target', 'generated',
        'tests', 'test', 'androidtest', 'fixtures', '__tests__', 'examples', 'venv'}
TEST = re.compile(r'(^test_|[._](test|spec)$|Tests?$|Spec$|\.min$)')
LIMIT = 1_048_576


def read_source(directory, name):
    require(stat.S_ISREG(os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode))
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), 'rb') as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode))
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT and b'\0' not in data)
    return data.decode('utf-8')


def scan(root, source, report):
    require(root.is_dir() and not root.is_symlink())
    unknown = report['unknown']

    def inaccessible(error):
        unknown.append(dict(source=source, reason=type(error).__name__))

    for path, dirs, files, directory in os.fwalk(root, onerror=inaccessible):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d.lower() not in SKIP)
        for name in sorted(files):
            entry = Path(name)
            if entry.suffix not in SOURCES or TEST.search(entry.stem) or name.startswith('.'):
                continue
            file = str(Path(path, name).relative_to(root))
            where = dict(source=source, file=file)
            try:
                names([file])
                text = read_source(directory, name)
            except (OSError, ValueError) as exc:
                unknown.append(dict(where, reason=type(exc).__name__))
                continue
            for line, key, access in keys(text, entry.suffix):
                try:
                    names([key])
                except ValueError:
                    unknown.append(dict(where, line=line, reason='unresolved_key'))
                    continue
                report['features'].setdefault(file, set()).add(key)
                report['evidence'].append(dict(where, line=line, key=key, access=access))


def discover(root, changed, baseline):
    report = dict(status='UNVERIFIED', authorized=False, complete=False, changed=sorted(set(changed)),
                  features={}, affected=[], evidence=[], unknown=[], baseline=baseline is not None)
    try:
        names(report['changed'])
        require(all('..' not in Path(p).parts and str(Path(p)) == p for p in changed))
        scan(root, 'candidate', report)
        if baseline is not None:
            require(not root.samefile(baseline))
            scan(baseline, 'baseline', report)
        features = {path: sorted(values) for path, values in sorted(report['features'].items())}
        report['features'] = features
        names(list(features))
        mapped = []
        for file in report['changed']:
            if file in features:
                mapped.append(file)
            else:
                report['unknown'].append(dict(file=file, reason='unmapped_change'))
        if mapped:
            report['affected'] = expand(features, mapped)
        if not report['unknown']:
            report['status'] = 'CANDIDATES'
    except (OSError, ValueError, RecursionError) as exc:
        report['unknown'].append(dict(reason=type(exc).__name__))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('changed', nargs='+')
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    result = discover(args.root, args.changed, args.baseline)
    print(json.dumps(result, default=sorted))
    sys.exit(0 if result['status'] == 'CANDIDATES' else 2)
