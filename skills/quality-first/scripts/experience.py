"""Audit bundled sources with --audit. Query options support existing callers only."""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_proof import directory
from boundary import require, unique
from outbound_files import path_rules, safe_name
from practice_analogy import comparisons
from practice_audit import HOW_TO_USE, audit, usage
from practice_catalog import load_catalog
from privacy import classify
from project_profile import inspect_project, physical_name
from qf_version import RELEASE


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never echo an accidental private argument in diagnostics.
        raise ValueError('INVALID_ARGUMENTS')


def options(arguments):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--audit', action='store_true', help='inventory bundled references only; use alone')
    legacy = parser.add_argument_group('Legacy query options (explicit callers only)')
    legacy.add_argument('--project', type=Path, help='approved project or narrower module')
    legacy.add_argument('--task', default='', help='short, public description; - reads standard input')
    legacy.add_argument('--topic', default='')
    legacy.add_argument('--stack', action='append', default=[])
    legacy.add_argument('--finding', action='append', default=[])
    legacy.add_argument('--local', type=Path)
    legacy.add_argument('--local-sha256')
    args = parser.parse_args(arguments)
    if args.audit:
        require(len(arguments) == 1)
        return args
    if args.task == '-':
        args.task = sys.stdin.buffer.read(4097).decode('utf-8')
    require(len(args.task.encode()) <= 4096 and len(args.topic) <= 80)
    require(len(args.stack) <= 24 and len(args.finding) <= 12)
    require(all(re.fullmatch('[a-zA-Z0-9+#_.-]{1,48}', s) for s in args.stack))
    require(args.project or args.task.strip() or args.stack or args.topic.strip() or args.finding)
    return args


def _require_external(parent, project):
    # Lexical prefixes miss case-insensitive, Unicode and // aliases. Compare
    # the very directory used for openat and its physical ancestors instead.
    selected = os.fstat(project)
    current = os.dup(parent)
    try:
        for _ in range(256):
            here = os.fstat(current)
            require(not os.path.samestat(here, selected))
            above = os.open('..', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = above
            if os.path.samestat(here, os.fstat(current)):
                return
        raise ValueError('INCOMPLETE_ANCESTRY')
    finally:
        os.close(current)


def _read_pairs(path, project, digest):
    name = physical_name(path)
    with directory(physical_name(project)) as selected, directory(name.parent) as parent:
        _require_external(parent, selected)
        fd = os.open(name.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 1048576)
            data = f.read(info.st_size + 1)
    require(len(data) == info.st_size and hashlib.sha256(data).hexdigest() == digest)
    records = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    require(isinstance(records, list) and len(records) <= 256)
    return records


def _local_file(project, path):
    # The external pin covers the list, not either file. Inspect metadata only.
    target = physical_name(project) / path
    try:
        with directory(target.parent) as parent:
            info = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unavailable'
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return 'unavailable'
    return 'nonempty' if info.st_size else 'empty'


def _local_pair(args, stacks):
    path = args.local
    if path is None:
        require(args.local_sha256 is None)
        return []
    require(args.project and args.topic and args.local_sha256)
    digest = args.local_sha256
    records = _read_pairs(path, args.project, digest)
    for row in records:
        require(isinstance(row, dict))
        if row.get('stack') not in stacks or row.get('topic') != args.topic:
            continue
        paths = set()
        for key in ('source', 'test'):
            value = row[key]
            require(isinstance(value, str) and re.fullmatch(r'[\w./+-]{1,200}', value))
            require(not path_rules(value))
            paths.add(safe_name(value))
        require(len(paths) == 2 and re.fullmatch('[a-z0-9-]{1,80}', row['topic']))
        avoid = row['avoid']
        require(isinstance(avoid, str) and avoid.strip() and len(avoid) <= 180 and avoid.isprintable())
        require(not classify(avoid))
        files = {key: _local_file(args.project, row[key]) for key in ('source', 'test')}
        if all(state == 'nonempty' for state in files.values()):
            use = dict(mode='verify-first', files=files, note='只核了文件元数据；先核对实际实现与配对断言。')
        else:
            use = dict(mode='counterexample-only', files=files, note='本地实现或测试缺失、为空或不可用，不能作样板。')
        return [dict(id='local:' + digest[:16], level='local', repo='local', family='local', topic=args.topic,
                     source=row['source'], test=row['test'], avoid=avoid, crossStack=False, usage=use,
                     why=dict(stacks=[row['stack']], concepts=[args.topic]),
                     ask='本地实现与这次用户动作和失败语义一致吗？', probe='核对对应测试能否区分本次改动及相邻行为。')]
    return []


def _empty_profile(*, partial):
    return dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[], partial=partial)


def match(args):
    today = date.today()
    if args.audit:
        cards = load_catalog(today=today)
        return dict(status='AUDITED', profile=_empty_profile(partial=False), guides=[], references=[],
                    audit=audit(cards, list(comparisons(cards)), today=today))
    from practice_match import suggest

    if args.project:
        profile = inspect_project(args.project, strict_root=True)
    else:
        profile = _empty_profile(partial=False)
    stacks = {s.lower() for s in args.stack}
    local = _local_pair(args, stacks.union(profile['languages'], profile['frameworks']))
    cards = load_catalog(today=today)
    references, guides = suggest(cards, profile, task=args.task, topic=args.topic, stacks=stacks,
                                 findings=args.finding)
    references = (local + references)[:3]
    for card in references:
        if card['level'] != 'local':
            card['usage'] = usage(card, today=today)
    # No task text, project root or arbitrary detected names in the result.
    result = dict(status='CANDIDATES' if references else 'NO_REFERENCE', profile=profile,
                  guides=guides, references=references)
    if references:
        result['howToUse'] = HOW_TO_USE
    return result


def main():
    try:
        result = match(options(sys.argv[1:]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, RuntimeError):
        result = dict(status='UNVERIFIED', profile=_empty_profile(partial=True), guides=[], references=[])
    result.update(schema='qf-experience/1', release=RELEASE, authorized=False, advisory=True)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    return 0 if result['status'] in ('CANDIDATES', 'AUDITED') else 2


if __name__ == '__main__':
    sys.exit(main())
