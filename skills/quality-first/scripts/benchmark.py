"""Offline reference matching and evidence triage. Never executes candidate code."""
import argparse
import json
from pathlib import Path
import sys
import subprocess

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from benchmark_delta import delta  # noqa: E402
from benchmark_match import detect, select  # noqa: E402
from benchmark_rules import AXES as AXES, blank_axes, build_index, compare, validate  # noqa: E402
from boundary import load, require  # noqa: E402

CATALOG = HERE.parent / 'references' / 'benchmarks.json'
PINNED = 'f77a588b9108e066aef48922e228e33d7267e349669c999d05d48736136b7306'


def catalog(path=CATALOG):
    require(path.is_file() and not path.is_symlink())
    data, digest = load(path)
    require(digest == PINNED)
    return data['cards']


def template(card, args):
    return dict(id=card['id'], baseline=PINNED, decision=args.decision, target=args.target,
                goal=args.goal, preserve=args.preserve, stack=card['stack'], topic=card['topic'],
                axes=blank_axes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('watch').add_argument('id')
    diff = commands.add_parser('delta')
    for field in ('policy', 'before', 'after', 'base', 'head'):
        diff.add_argument('--' + field, required=True)
    match = commands.add_parser('match')
    source = match.add_mutually_exclusive_group(required=True)
    source.add_argument('--project', type=Path)
    source.add_argument('--stack', action='append')
    match.add_argument('--topic')
    for name in ('template', 'index', 'compare'):
        cmd = commands.add_parser(name)
        cmd.add_argument('id')
        cmd.add_argument('--decision', required=True)
        cmd.add_argument('--target', required=True)
        if name == 'template':
            for key in ('goal', 'preserve'):
                cmd.add_argument('--' + key, required=True)
        else:
            cmd.add_argument('file', type=Path)
            cmd.add_argument('--evidence-dir', type=Path, required=name == 'index')
            if name == 'compare':
                cmd.add_argument('--index-sha256')
    args = parser.parse_args()
    cards = catalog()
    if args.action == 'delta':
        policy, digest = load(args.policy)
        code, report = delta(policy, load(args.before)[0], load(args.after)[0], args.base, args.head)
        report.update(policyHash=digest, base=args.base, head=args.head)
        return code, report
    if args.action == 'match':
        stacks = detect(args.project) if args.project else args.stack
        hits = select(cards, stacks, args.topic)
        return (0 if hits else 2), dict(advisory=True, stacks=stacks, references=hits,
                                        status='CANDIDATES' if hits else 'NO_REFERENCE')
    card = next((c for c in cards if c['id'] == args.id), None)
    require(card is not None)
    if args.action == 'template':
        return 0, template(card, args)
    if args.action == 'watch':
        from benchmark_watch import inspect
        return inspect(card)
    entry, _ = load(args.file)
    require(isinstance(entry, dict) and entry.get('target') == args.target)
    if args.action == 'index':
        validate(card, entry, PINNED, args.decision)
        return 0, build_index(entry, args.evidence_dir)
    code, result = compare(card, entry, PINNED, args.decision,
                           evidence_dir=args.evidence_dir, index_sha256=args.index_sha256)
    result.update(advisory=True, reference=card, comparison=entry, authorized=False)
    return code, result


if __name__ == '__main__':
    try:
        code, output = main()
    except (ValueError, OSError, RecursionError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        code, output = 2, {'status': 'UNVERIFIED', 'reason': type(exc).__name__, 'authorized': False}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    sys.exit(code)
