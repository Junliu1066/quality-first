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
PR = Path(__file__).resolve().parents[1] / 'pr'
WITH_RELATIONS = all((PR / name).is_file() for name in ('relations.py', 'symbols.py'))
if WITH_RELATIONS:
    sys.path.insert(0, str(PR))
    import relations
    from symbols import extract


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
    files, features = {}, {}
    remaining = 32 * LIMIT

    def inaccessible(error):
        unknown.append(dict(source=source, reason=type(error).__name__))

    for path, dirs, entries, directory in os.fwalk(root, onerror=inaccessible):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d.lower() not in SKIP)
        for name in sorted(entries):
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
            if WITH_RELATIONS:
                data = text.encode('utf-8')
                if len(files) >= 2048 or len(data) > remaining:
                    unknown.append(dict(where, reason='relation_scan_limit'))
                else:
                    files[file] = data
                    remaining -= len(data)
            for line, key, access in keys(text, entry.suffix):
                try:
                    names([key])
                except ValueError:
                    unknown.append(dict(where, line=line, reason='unresolved_key'))
                    continue
                features.setdefault(file, set()).add(key)
                report['features'].setdefault(file, set()).add(key)
                report['evidence'].append(dict(where, line=line, key=key, access=access))
    if WITH_RELATIONS:
        investigate(files, {p: sorted(v) for p, v in features.items()}, source, report)


def investigate(files, features, source, report):
    # Never seed the graph with the legacy, merged field inventory of two trees.
    facts = {path: extract(path, files) for path in files}
    relations.enrich(files, facts)
    seeds = set(report['changed'])
    shared = sorted(seeds.intersection(features))
    if shared:
        seeds.update(expand(features, shared))
    # Restart directional search only across a new shared key, never at an
    # arbitrary common dependency. Bound alternating key/import chains.
    reached = set()
    for _ in range(8):
        edges = relations.context(facts, seeds)
        reached.update(edge[key] for edge in edges for key in ('source', 'consumer'))
        shared = sorted(reached.intersection(features))
        extra = set(expand(features, shared)) - reached - seeds if shared else set()
        if not extra:
            break
        reached.update(extra)
        seeds.update(extra)
    else:
        report['unknown'].append(dict(source=source, reason='relation_scan_limit'))
    report['affected'] = sorted(reached.union(report['affected']))
    report['relations'].extend(dict(snapshot=source, **edge) for edge in edges)
    for path in sorted((reached | seeds).intersection(files)):
        for reason, line in facts[path].gaps.items():
            entry = dict(source=source, file=path, line=line, reason=reason)
            if reason == 'UNSUPPORTED_SOURCE':
                report['limitations'].append(entry)
            else:
                report['unknown'].append(entry)


def discover(root, changed, baseline):
    report = dict(status='UNVERIFIED', authorized=False, complete=False, changed=sorted(set(changed)),
                  features={}, affected=[], evidence=[], unknown=[], relations=[], limitations=[],
                  baseline=baseline is not None)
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
            elif file not in report['affected']:
                report['unknown'].append(dict(file=file, reason='unmapped_change'))
        if mapped:
            report['affected'] = sorted(set(report['affected']).union(expand(features, mapped)))
        names(report['affected'])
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
