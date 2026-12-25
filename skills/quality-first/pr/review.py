"""Quality First — inspect a proposed integration, never approve a merge."""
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
import brief  # noqa: E402
import contract  # noqa: E402
import delivery  # noqa: E402
from delivery_git import git  # noqa: E402
import evidence  # noqa: E402
import impact  # noqa: E402
import isolation  # noqa: E402
import outcomes  # noqa: E402
from qf_version import RELEASE  # noqa: E402
import reconcile  # noqa: E402
import report  # noqa: E402
import repository  # noqa: E402
import scope08  # noqa: E402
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
    parser.add_argument('--strict', action='store_true', help='要求位置覆盖与独立答卷核验，缺证不执行')
    parser.add_argument('--reconcile', type=Path, help='仓外固定的独立证据及答卷清单')
    parser.add_argument('--managed', action='store_true', help='仅在外部已隔离的受信环境运行固定测试')
    parser.add_argument('--behavior', type=Path, help='仓外受保护的业务计划，默认只读')
    parser.add_argument('--observer', type=Path, help='计划固定的独立观测器，禁止指向候选')
    parser.add_argument('--exercise', action='store_true', help='仅在外部隔离的静止副本执行受信行为对照，需 --expect')
    parser.add_argument('--github', help='授权通过本机 gh 读取指定 OWNER/REPO 的协作信息')
    parser.add_argument('--target', help='GitHub 目标分支短名')
    parser.add_argument('--pr', type=int, help='指定开放 PR 编号')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    parser.add_argument('--locations', action='store_true', help='在本地展示非敏感相对路径')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--brief', action='store_true', help='只读 JSON 分组摘要')
    view.add_argument('--detail', help='按组 ID 展开只读 JSON，须 --expect')
    view.add_argument('--sites', action='store_true', help='列出变更位置，供独立业务映射')
    parser.add_argument('--scope-plan', type=Path, help='仓外行为与位置映射')
    parser.add_argument('--basis-index', type=Path, help='由独立审查方保护的依据索引')
    parser.add_argument('--isolation-plan', type=Path, help='独立审查方固定的子包、父树、依赖和隔离条件')
    parser.add_argument('--scope-before', type=Path, help='保留父树相对路径的完整旧子包导出')
    parser.add_argument('--scope-after', type=Path, help='保留父树相对路径的完整新子包导出')
    switches = [word.partition('=')[0] for word in sys.argv[1:] if word.startswith('--')]
    if (any(not word.strip() or word.endswith('=') and word.startswith('--') for word in sys.argv[1:])
            or any(switches.count(key) > 1 for key in set(switches) - {'--peer'})):
        raise ValueError('INVALID_INPUT')
    args = parser.parse_args()
    if (args.strict or args.reconcile) and (not args.root or args.github or args.study or args.sites):
        raise ValueError('INVALID_INPUT')
    isolated = (args.isolation_plan, args.scope_before, args.scope_after)
    if any(isolated) and not (all(isolated) and args.before and args.scope_plan and args.behavior and not args.deep):
        raise ValueError('INVALID_INPUT')
    if (args.scope_plan is None) != (args.basis_index is None):
        raise ValueError('INVALID_INPUT')
    if (args.scope_plan or args.sites) and (not args.root or not args.json or args.github or args.study
            or args.detail or args.brief or args.sites and (args.exercise or args.managed or args.scope_plan)):
        raise ValueError('INVALID_INPUT')
    if (args.brief or args.detail is not None) and (
            not args.json or not args.root or args.managed or args.exercise or args.study or args.github
            or args.detail is not None and (not args.expect or not re.fullmatch('[a-f0-9]{24}', args.detail))):
        raise ValueError('INVALID_INPUT')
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
    if 'scopeStamp' in result:
        parameters.append(result['scopeStamp'])
    if 'isolationStamp' in result:
        parameters.append(result['isolationStamp'])
    parameters.extend((result.get('local'), result.get('indexStamp'), args.strict, _build()))
    return hashlib.sha256(json.dumps(parameters, sort_keys=True).encode()).hexdigest()


def _build():
    fingerprint = hashlib.sha256()
    for directory in (HERE, SCRIPTS):
        for file in sorted(directory.iterdir()):
            if file.suffix in {'.py', '.cjs', '.go'} and file.is_file():
                fingerprint.update((directory.name + '/' + file.name).encode() + b'\0' + hashlib.sha256(file.read_bytes()).digest())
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
                modeChanges=modes ^ executable, findings=findings, local=counts,
                indexStamp=hashlib.sha256(git(root, 'ls-files', '--stage', '-v', '-z')).hexdigest())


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


def _execution(args, pair, policy, result, bundle, child=None):
    findings = result['findings']
    allowed = bool(args.expect) and all(
        f['level'] == 'warn' or f['code'] in {'UNSUPPORTED_SOURCE', 'DYNAMIC_ACCESS', 'SQL_DYNAMIC',
                                              'WEB_TEMPLATE_STATIC', 'WEB_COMPILER_REQUIRED',
                                              'CONTRACT_SCAN_LIMIT', 'TEST_ANALYSIS_LIMITED'}
        for f in findings)
    if child is not None:
        allowed = bool(args.expect) and all(isolation.permits(item, child) for item in findings)
    elif allowed and (args.managed or args.exercise):
        unsafe = evidence.unsafe_snapshot(pair, args.managed)
        if unsafe:
            findings.append(dict(code='UNSAFE_SNAPSHOT', level='block', snapshot=unsafe))
            allowed = False
    if args.managed:
        if not args.expect or not policy.get('checks'):
            findings.append(dict(code='RUN_NOT_PINNED', level='gap'))
        elif allowed:
            evidence.compare(pair, policy['checks'], result)
    behavior.assess(bundle, child if child is not None else pair, result, args.exercise and allowed, policy.get('checks'))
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
    directories = isolation.roots(args) if args.isolation_plan else None
    root = args.root = args.root.resolve(strict=True)
    previous = args.before.resolve(strict=True) if args.before else None
    roots = directories or ([root, previous] if previous else [root])
    policy, digest = contract.read_policy(args.policy, roots)
    args.tools = stacks.tools(args, roots)
    policy['_tools'] = args.tools
    result.update(scope='exports' if previous else 'worktree' if args.worktree else 'git',
                  policy=digest, intent=policy.get('intent'))
    if args.worktree:
        pair = _local(root)
        result.update(local=pair['local'], indexStamp=pair['indexStamp'])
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
    scope = None
    if args.sites or args.scope_plan:
        result['sites'] = scope08.inventory(pair)
    if args.scope_plan:
        scope = scope08.read(args, roots, pair['tree'])
        result['scopeStamp'] = scope[2]

    def retain_names(plan):
        if not scope:
            return
        trusted = scope08.prepare(scope, (plan,), result['sites'])
        ids = {key: item['id'] for key, item in scope[0].items() if key in trusted}
        result['_behaviorIds'] = ids
        if directories:
            result['isolated'] = [dict(behaviorId=name, parentTree=pair['tree'], scopeTree=None,
                                       state='unresolved', blockedBy=[]) for name in ids.values()]

    bundle = behavior.read(args, roots, pair['tree'], stale_names=retain_names)
    if bundle:
        result['behaviorPlan'] = bundle[1]
    if scope:
        result['_behaviorIds'] = {key: item['id'] for key, item in scope[0].items()}
        trusted = scope08.prepare(scope, bundle, result['sites'])
        result['_targets'] = scope08.direct_targets(scope, trusted, result['sites'])
        if trusted != scope[0].keys():
            result['findings'].append(dict(code='BASIS_UNVERIFIED', level='gap'))
    child = isolation.prepare(args, roots, pair, policy, result, scope, bundle) if directories else None
    result['subject'] = _subject(result, digest, args)
    result['timingLeads'] = [p for p in result['affected']
                             if any(advisor.timing(p, (pair[version] or {}).get(p)) for version in ('after', 'before'))]
    result['reviewTasks'] = advisor.agenda(result, {stacks.language(p) for p in result['timingLeads']})
    if args.expect and args.expect != result['subject']:
        result['findings'].append(dict(code='SUBJECT_CHANGED', level='stale'))
    elif args.study:
        advisor.study(result)

    def linked_receipt():
        targets = scope08.expected_targets(scope, bundle) if args.strict else None
        return reconcile.review(args.reconcile, result['subject'], roots=roots, targets=targets)

    if args.strict and scope and bundle:
        targets = result.get('_targets', {})
        rules = bundle[0]['rules']
        if ({s['siteId'] for s in targets.values()} != {s['siteId'] for s in result['sites']}
                or any(rule['id'] not in targets or targets[rule['id']]['kind'] != 'definition'
                       or targets[rule['id']]['path'] != rule['entry'] or rule['entry'] != rule['fault']['path']
                       for rule in rules)):
            result['findings'].append(dict(code='SCOPE_REQUIRED', level='gap'))
    elif args.strict:
        result['findings'].append(dict(code='SCOPE_REQUIRED', level='gap'))
    if args.reconcile and not any(f['level'] == 'stale' for f in result['findings']):
        verification = linked_receipt()
        result['reconciliation'] = verification
        if verification['status'] == 'BLOCK':
            result['findings'].append(dict(code='RECONCILE_VIOLATION', level='block'))
        if not verification.get('confirmed'):
            result['findings'].append(dict(code='CLAIMS_UNVERIFIED', level='gap'))
    elif args.strict:
        result['findings'].append(dict(code='CLAIMS_UNVERIFIED', level='gap'))

    def inputs_fresh():
        return (('reconciliation' not in result or linked_receipt() == result['reconciliation'])
                and contract.read_policy(args.policy, roots)[1] == digest
                and (not scope or scope08.read(args, roots, pair['tree'])[2] == scope[2])
                and (not bundle or behavior.read(args, roots, pair['tree'])[1] == bundle[1])
                and result['subject'] == _subject(result, digest, args))

    def isolated_fresh():
        return (isolation.fresh(args, roots, child, result) and contract.directory(previous)[2] == pair['base']
                and contract.directory(root)[2] == pair['head'] and inputs_fresh())

    if child and args.exercise and not isolated_fresh():
        raise ValueError('ISOLATION_STALE')
    _execution(args, pair, policy, result, bundle, child)
    if scope:
        scope08.assess(scope, trusted, result['sites'], result)
    if child:
        if not isolated_fresh():
            raise ValueError('ISOLATION_STALE')
        return
    if args.worktree:
        second = _local(root)
        fresh = all(second[k] == pair[k] for k in ('base', 'head', 'local', 'indexStamp', 'findings'))
    elif previous:
        fresh = contract.directory(previous)[2] == pair['base'] and contract.directory(root)[2] == pair['head']
    else:
        refs = [(args.base, pair['base']), (args.head or 'HEAD', pair['head'])]
        refs.extend((ref, peer['head']) for ref, peer in zip(args.peer, result['peers'], strict=True))
        fresh = all(repository.resolve(root, ref) == pinned for ref, pinned in refs)
    if not fresh or not inputs_fresh():
        result['findings'].append(dict(code='SUBJECT_CHANGED', level='stale'))


def main():
    # Keep the historical wire contract separate from the actual candidate identity.
    result = dict(version='0.8.0-rc.1', release=RELEASE, build=None, authorized=False, findings=[], runs=[], changed=[], affected=[],
                  changedCount=0, affectedCount=0, peers=[], conflicts=[], complete=False,
                  reviewTasks=[], coverage=[], impactLinks=[], obligations=[], relations=[])
    args = None
    try:
        result['build'] = _build()
        args = options()
        if args.strict:
            result['version'] = result['release']
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            inspect(args, result)
    except (OSError, TypeError, KeyError, ValueError, RuntimeError, OverflowError) as error:
        reason = str(error) if isinstance(error, ValueError) else ''
        reason = reason if re.fullmatch('[A-Z_]{3,64}', reason) else 'INSPECTION_INCOMPLETE'
        stale = reason in ('GITHUB_STALE', 'BEHAVIOR_STALE', 'STALE_SCOPE_PLAN', 'ISOLATION_STALE') or 'subject' in result
        level = 'block' if reason == 'UNSAFE_SNAPSHOT' else 'stale' if stale else 'gap'
        result['findings'].append(dict(code=reason, level=level))
    result.pop('_targets', None)
    if args and args.strict and not any(f['level'] in {'gap', 'stale', 'block'} for f in result['findings']):
        if result.get('scopeAssessment', {}).get('overall') != 'verified':
            result['findings'].append(dict(code='SCOPE_REQUIRED', level='gap'))
    if args and args.strict and result.get('reconciliation', {}).get('status') == 'MATCH' and any(
            f['code'] == 'RULE_VIOLATION' for f in result['findings']):
        result['reconciliation'].update(confirmed=False, status='UNVERIFIED')
        result['findings'].append(dict(code='CLAIMS_UNVERIFIED', level='gap'))
    if 'isolated' in result:
        isolation.finish(result)
    code = report.finish(result, args and args.locations)
    if args and (args.brief or args.detail):
        result = brief.summarize(result, args.detail)
        if 'error' in result and not code:
            result['status'] = report.STATUS[2]
            code = 2
    print(report.render(result, code, '--json' in sys.argv[1:]))
    return code


if __name__ == '__main__':
    sys.exit(main())
