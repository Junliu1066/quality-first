"""Compare independently pinned dependency maps without changing strict delta semantics."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_delta import delta, reachable, violations  # noqa: E402
from boundary import bypass, load, require, review  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('invalid arguments')


def inputs():
    parser = Parser(description=__doc__, allow_abbrev=False)
    for name in ('policy', 'before', 'after', 'history'):
        for suffix in ('', '-sha256'):
            parser.add_argument('--' + name + suffix, action='append', required=name != 'history')
    for name in ('base', 'head', 'prior'):
        parser.add_argument('--' + name, action='append', required=name != 'prior')
    args = vars(parser.parse_args())
    require(all(len(values) == 1 for values in args.values() if values))
    args = {key: values[0] for key, values in args.items() if values}
    require(('history' in args) == ('history_sha256' in args) == ('prior' in args))
    for name in ('policy', 'before', 'after', 'history'):
        if name in args:
            path = Path(args[name])
            require(path.is_file() and not path.is_symlink())
            args[name], digest = load(path)
            require(digest == args[name + '_sha256'])
    return args


def exposure(policy, before, after, remaining):
    # A writer or offending edge may be unchanged while a second caller gains access.
    reverse = []
    for graph in (before, after):
        parents = defaultdict(list)
        for source, targets in graph.items():
            for target in targets:
                parents[target].append(source)
        reverse.append(parents)
    groups = defaultdict(list)
    for key in remaining:
        node = key[-1] if key[0] == 'writer' else key[-2]
        if key[0] == 'writer':
            stop = policy['owners'][key[1]]
        else:
            stop = policy['rules'][key[1] - 1]['via'] if key[0] == 'path' else None
        groups[node, stop].append(key)
    for (node, stop), keys in groups.items():
        gained = reachable(reverse[1], node, stop) - reachable(reverse[0], node, stop)
        # The owner is a write restriction, not a blanket exemption for downstream writes.
        writers = set()
        if any(key[0] == 'writer' for key in keys):
            writers = reachable(reverse[1], node, None) - reachable(reverse[0], node, None)
        for key in keys:
            callers = gained | writers if key[0] == 'writer' else gained
            if callers:
                yield dict(violation=key, callers=sorted(callers))


def compare(args):
    policy, before, after = args['policy'], args['before'], args['after']
    # delta calls boundary.review on both exact subjects and preserves its witnesses.
    code, report = delta(policy, before, after, args['base'], args['head'])
    old, new = before['graph'], after['graph']
    gaps = []
    if old.keys() - new.keys():
        gaps.append('SCOPE_SHRANK_OR_UNMAPPED_RENAME')
    # A missing route is not evidence that the required intermediary now handles it.
    for index in sorted({key[1] for key in report['removed'] if key[0] == 'path'}):
        rule = policy['rules'][index - 1]
        if not bypass(new, rule['from'], rule['to'], None):
            gaps.append(f'NO_ROUTE:{index}')
    history = args.get('history')
    if 'history' in args:
        require(args['prior'] not in (args['base'], args['head']))
        review(policy, history, args['prior'])
        if history['graph'].keys() - old.keys():
            gaps.append('HISTORY_SCOPE_CHANGED')
    graphs = [old, new] + ([history['graph']] if history else [])
    if (policy['rules'] or policy['noCycles']) and not all(any(graph.values()) for graph in graphs):
        gaps.append('EMPTY_GRAPH_MATCH')
    identity = {k: v for k, v in args.items() if k.endswith('_sha256') or k in ('base', 'head', 'prior')}
    if gaps:
        status = report['status'] if code else 'UNVERIFIED'
        return code or 2, dict(status=status, gaps=gaps, strictStatus=report['status'],
                               witnesses=report['witnesses'], authorized=False, **identity)
    added = report['introduced']
    activated = [key for key in added if key[0] != 'writer' and key[-1] in old.get(key[-2], ())]
    worsened = list(exposure(policy, old, new, report['remaining']))
    recurred = sorted(set(added) & violations(policy, history)) if history else None
    impact = 'NEW_OR_WORSE' if added or worsened else 'LEGACY_ONLY' if code else 'NO_CURRENT_VIOLATION'
    report.update(impact=impact, activated=activated, worsened=worsened, recurred=recurred, gaps=[], **identity)
    return code, report


if __name__ == '__main__':
    try:
        exit_code, output = compare(inputs())
    except (OSError, ValueError, TypeError, RecursionError):
        exit_code, output = 2, dict(status='UNVERIFIED', gaps=['INVALID_INPUT_OR_PIN'], authorized=False)
    print(json.dumps(output, separators=(',', ':')))
    sys.exit(exit_code)
