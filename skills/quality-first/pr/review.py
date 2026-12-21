"""Quality First 0.6 — inspect a proposed integration, never approve a merge."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import warnings

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
sys.path[:0] = [str(HERE), str(SCRIPTS)]
import advisor  # noqa: E402
import behavior  # noqa: E402
import contract  # noqa: E402
import delivery  # noqa: E402
from delivery_git import git  # noqa: E402
import evidence  # noqa: E402
import impact  # noqa: E402
import outcomes  # noqa: E402
import report  # noqa: E402
import repository  # noqa: E402
import stacks  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('INVALID_INPUT')


def options():
    parser = Parser(description='检查两次提交、两份导出目录或指定 GitHub 仓库。不提交、不授予合并许可。',
                    allow_abbrev=False)
    parser.add_argument('root', type=Path, nargs='?', help='受审 Git 根或新版导出目录')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--base', help='完整目标提交号或 refs/heads/...、refs/remotes/...')
    source.add_argument('--before', type=Path, help='旧版导出目录（无需 Git）')
    source.add_argument('--worktree', action='store_true', help='对照 HEAD 与当前文件，包含未忽略的新文件')
    parser.add_argument('--head', help='候选提交，默认 HEAD')
    parser.add_argument('--peer', action='append', default=[], help='并行分支的完整引用或提交号，最多 8 个')
    parser.add_argument('--policy', type=Path, help='仓库外受信 JSON 规则')
    parser.add_argument('--deep', action='store_true', help='使用独立安装的 Go 和 Node 解析源码，不运行项目')
    parser.add_argument('--typescript', type=Path, help='指定仓外受信 TypeScript 5.9.3 库文件，需 --deep')
    parser.add_argument('--study', action='store_true', help='通过 gh 核实固定公开上游的源码与测试，不发送项目内容')
    parser.add_argument('--expect', help='前次审查指纹；不符时拒绝执行')
    parser.add_argument('--managed', action='store_true', help='仅在外部已隔离的受信环境运行固定测试')
    parser.add_argument('--behavior', type=Path, help='仓外受保护的业务计划，默认只读')
    parser.add_argument('--observer', type=Path, help='计划固定的独立观测器，禁止指向候选')
    parser.add_argument('--exercise', action='store_true', help='仅在外部隔离的静止副本执行受信行为对照，需 --expect')
    parser.add_argument('--github', help='授权通过本机 gh 读取指定 OWNER/REPO 的协作信息')
    parser.add_argument('--target', help='GitHub 目标分支短名')
    parser.add_argument('--pr', type=int, help='指定开放 PR 编号')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    parser.add_argument('--locations', action='store_true', help='在本地展示非敏感相对路径')
    switches = [word.partition('=')[0] for word in sys.argv[1:] if word.startswith('--')]
    if (any(not word.strip() or word.endswith('=') and word.startswith('--') for word in sys.argv[1:])
            or any(switches.count(key) > 1 for key in set(switches) - {'--peer'})):
        raise ValueError('INVALID_INPUT')
    args = parser.parse_args()
    if (args.expect is not None and not re.fullmatch('[a-f0-9]{64}', args.expect)
            or len(args.peer) > 8 or len(set(args.peer)) != len(args.peer)
            or (args.github is None) != (args.target is None)
            or args.pr is not None and args.github is None
            or args.root is None and (not args.github or args.base or args.before or args.head or args.worktree
                                      or args.policy or args.managed or args.peer or args.expect)
            or args.root is not None and not (args.before or args.base or args.worktree)
            or (args.before or args.worktree) and (args.github or args.managed or args.peer or args.head)
            or args.typescript and not args.deep or (args.study or args.deep) and args.root is None
            or (args.behavior is None) != (args.observer is None)
            or args.behavior and (not args.root or args.worktree)
            or args.exercise and not args.behavior
            or (args.github or args.study) and (args.managed or args.exercise)):
        raise ValueError('INVALID_INPUT')
    return args


def _subject(result, digest, args):
    # No run result belongs in the pin: fresh checks must be done on every invocation.
    parameters = [result['scope'], result['base'], result['head'], result['tree'], digest, sys.version,
                  result.get('behaviorPlan'),
                  args.github, args.target, args.pr, [p['head'] for p in result['peers']], args.deep,
                  {k: stacks.digest(p) if p else None for k, p in args.tools.items()}, result.get('coverage')]
    fingerprint = hashlib.sha256(json.dumps(parameters).encode())
    for directory in (HERE, SCRIPTS):
        for file in sorted(directory.iterdir()):
            if file.suffix in {'.py', '.cjs', '.go'} and file.is_file():
                fingerprint.update(file.name.encode() + b'\0' + hashlib.sha256(file.read_bytes()).digest())
    return fingerprint.hexdigest()


def _local(root):
    tip = repository.resolve(root, 'HEAD')
    current = dict(issues=set())
    delivery.worktree(root, current)
    tree = git(root, 'rev-parse', tip + '^{tree}').strip()
    old, executable = repository.snapshot(root, tree)
    listing = git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
    selected = set(listing.decode().split('\0')[:-1])
    new, modes, digest = contract.directory(root, selected)
    findings = []
    counts = current['worktree']
    if counts['conflicts']:
        findings.append(dict(code='INDEX_CONFLICT', level='block'))
    if counts['staged'] and (counts['unstaged'] or counts['untracked']):
        findings.append(dict(code='INDEX_DIFFERS', level='gap'))
    if current['issues'] - {'DIRTY', 'DETACHED'}:
        findings.append(dict(code='INDEX_UNCERTAIN', level='gap'))
    return dict(base=tip, head=digest, tree=digest, before=old, after=new, conflicts=[],
                executables={'base': executable, 'merged': modes},
                modeChanges=modes ^ executable, findings=findings, local=counts)


def _history(result, pair, args):
    result['history'] = {k: pair[k] for k in ('ancestor', 'ahead', 'behind', 'sameTree')}
    findings = result['findings']
    if pair['sameTree'] and pair['base'] != pair['head']:
        findings.append(dict(code='SAME_TREE', level='warn'))
    elif pair['behind']:
        findings.append(dict(code='BEHIND_TARGET', level='warn'))
    if (args.base.startswith('refs/remotes/') and not args.github
            or (args.head or '').startswith('refs/remotes/') and not args.pr
            or any(ref.startswith('refs/remotes/') for ref in args.peer)):
        findings.append(dict(code='REMOTE_CACHE', level='gap'))
    if args.head in (None, 'HEAD') and git(args.root, 'status', '--porcelain=v1', '-z',
                                           '--ignore-submodules=all', '--untracked-files=normal'):
        findings.append(dict(code='WORKTREE_EXCLUDED', level='gap'))


def _peer(root, result, ref, policy):
    peer = repository.inspect_pair(root, result['base'], ref)
    tip = peer['head']
    affected = impact.changes(peer)
    if peer['tree'] and affected:
        affected = impact.trace(peer['before'], peer['after'], affected, policy)['affected']
    overlap = sorted(set(result['affected']) & set(affected))
    pair = repository.inspect_pair(root, result['head'], tip)
    result['peers'].append(dict(head=tip, overlap=overlap, conflicts=pair['conflicts'],
                                pairTree=pair['tree'], targetConflict=peer['tree'] is None))
    if overlap:
        result['findings'].append(dict(code='PEER_OVERLAP', level='warn', related=overlap[:20]))
    if peer['tree'] is None:
        result['findings'].append(dict(code='PEER_TARGET_CONFLICT', level='warn', related=peer['conflicts']))
    if pair['tree'] is None:
        result['findings'].append(dict(code='PEER_CONFLICT', level='warn', related=pair['conflicts']))


def _remote(args, result):
    import github
    remote = github.collect(args.github, args.target, args.pr)
    result['findings'].extend(remote.pop('findings'))
    result['remote'] = remote
    if args.root is not None:
        if (remote['base'] != result['base'] or args.pr is not None and remote['head'] != result['head']
                or remote.get('mergeTree') and remote['mergeTree'] != result['tree']):
            result['findings'].append(dict(code='GITHUB_STALE', level='stale'))


def _execution(args, pair, policy, result, bundle):
    findings = result['findings']
    allowed = bool(args.expect) and all(
        f['level'] == 'warn' or f['code'] in {'UNSUPPORTED_SOURCE', 'DYNAMIC_ACCESS', 'SQL_DYNAMIC',
                                              'WEB_TEMPLATE_STATIC', 'WEB_COMPILER_REQUIRED',
                                              'CONTRACT_SCAN_LIMIT', 'TEST_ANALYSIS_LIMITED'}
        for f in findings)
    if allowed and (args.managed or args.exercise):
        unsafe = evidence.unsafe_snapshot(pair, args.managed)
        if unsafe:
            findings.append(dict(code='UNSAFE_SNAPSHOT', level='block', snapshot=unsafe))
            allowed = False
    if args.managed:
        if not args.expect or not policy.get('checks'):
            findings.append(dict(code='RUN_NOT_PINNED', level='gap'))
        elif allowed:
            evidence.compare(pair, policy['checks'], result)
    behavior.assess(bundle, pair, result, args.exercise and allowed, policy.get('checks'))
    outcomes.obligations(result, pair)
    modes = pair['executables']
    documents = all(Path(name).suffix.lower() in ('.md', '.rst', '.adoc')
                    and name not in modes['base'] and name not in modes['merged'] for name in result['changed'])
    if not result['runs'] and (policy.get('checks') or (
            not result.get('business', {}).get('executed') and (not documents or pair['modeChanges']))):
        findings.append(dict(code='NO_EXECUTION', level='gap'))


def inspect(args, result):
    if not args.root:
        result['scope'] = 'github_metadata_only'
        _remote(args, result)
        return
    root = args.root = args.root.resolve(strict=True)
    previous = args.before.resolve(strict=True) if args.before else None
    roots = [root, previous] if previous else [root]
    policy, digest = contract.read_policy(args.policy, roots)
    args.tools = stacks.tools(args, roots)
    policy['_tools'] = args.tools
    result.update(scope='exports' if previous else 'worktree' if args.worktree else 'git',
                  policy=digest, intent=policy.get('intent'))
    if args.worktree:
        pair = _local(root)
        result['local'] = pair['local']
    elif previous:
        pair = contract.exports(previous, root)
    else:
        pair = repository.inspect_pair(root, args.base, args.head or 'HEAD')
        if pair['tree']:
            pair['modeChanges'] |= pair['executables']['base'] ^ pair['executables']['merged']
    result.update({k: pair[k] for k in ('base', 'head', 'tree')})
    if result['scope'] == 'git':
        _history(result, pair, args)
    impact.assess(pair, policy, result)
    for ref in args.peer:
        _peer(root, result, ref, policy)
    if args.github:
        _remote(args, result)
    bundle = behavior.read(args, roots, pair['tree'])
    if bundle:
        result['behaviorPlan'] = bundle[1]
    result['subject'] = _subject(result, digest, args)
    result['reviewTasks'] = advisor.agenda(result)
    if args.expect and args.expect != result['subject']:
        result['findings'].append(dict(code='SUBJECT_CHANGED', level='stale'))
    elif args.study:
        advisor.study(result)
    _execution(args, pair, policy, result, bundle)
    if args.worktree:
        second = _local(root)
        fresh = all(second[k] == pair[k] for k in ('base', 'head', 'local', 'findings'))
    elif previous:
        fresh = contract.directory(previous)[2] == pair['base'] and contract.directory(root)[2] == pair['head']
    else:
        refs = [(args.base, pair['base']), (args.head or 'HEAD', pair['head'])]
        refs.extend((ref, peer['head']) for ref, peer in zip(args.peer, result['peers'], strict=True))
        fresh = all(repository.resolve(root, ref) == pinned for ref, pinned in refs)
    if (not fresh or contract.read_policy(args.policy, roots)[1] != digest
            or bundle and behavior.read(args, roots, pair['tree'])[1] != bundle[1]
            or result['subject'] != _subject(result, digest, args)):
        result['findings'].append(dict(code='SUBJECT_CHANGED', level='stale'))


def main():
    result = dict(version='0.6', authorized=False, findings=[], runs=[], changed=[], affected=[],
                  changedCount=0, affectedCount=0, peers=[], conflicts=[], complete=False,
                  reviewTasks=[], coverage=[], impactLinks=[], obligations=[], relations=[])
    args = None
    try:
        args = options()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            inspect(args, result)
    except (OSError, TypeError, KeyError, ValueError, RuntimeError, OverflowError) as error:
        reason = str(error) if isinstance(error, ValueError) else ''
        reason = reason if re.fullmatch('[A-Z_]{3,64}', reason) else 'INSPECTION_INCOMPLETE'
        stale = reason in ('GITHUB_STALE', 'BEHAVIOR_STALE') or 'subject' in result
        result['findings'].append(dict(code=reason, level='stale' if stale else 'gap'))
    code = report.finish(result, args and args.locations)
    print(report.render(result, code, '--json' in sys.argv[1:]))
    return code


if __name__ == '__main__':
    sys.exit(main())
