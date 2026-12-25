"""Render the same decision for product owners and local engineering tools."""
from collections import Counter
import hashlib
import json
import re

from outbound_files import path_rules
import navigation
import outcomes


STATUS = ('SCOPED_CHECK', 'BLOCK', 'UNVERIFIED', 'STALE')
LABELS = ('限定检查完成', '阻断', '待核实', '证据已过期')
LEVEL = {'block': '阻断', 'stale': '过期', 'gap': '待核实', 'warn': '提醒'}
ADVICE = {
    'SITE_NOT_PROVEN': '每个变更函数需独立反证，核对目标输入、调用记录和实际返回值。',
    'SCOPE_REQUIRED': '高风险检查需要外部固定的位置、行为与预期。',
    'CLAIMS_UNVERIFIED': '核对独立来源、当前对象、答案方向和完整性。',
    'RECONCILE_VIOLATION': '独立记录存在确定差异；检查对应步骤，不用缺证项抵消。',
    'TEST_COMMENT_REVIEW': '测试注释发生变化；核实工具指令、构建和用例发现没有改变。',
    'TEST_ADDITION_REVIEW': '核实新增用例不影响已有夹具、注册顺序和原有断言。',
    'SCOPE_LIMIT': '位置超过预算。按独立依赖闭包拆批，另核跨批接口，不合并为整体通过。',
    'TREE_LIMIT': '快照超限。清点依赖后用受控导出审查各批，未覆盖范围保持待核实。',
    'ISOLATED_ONLY': '只核验了局部范围；恢复完整依赖后，在父快照重验。',
    'INVALID_ISOLATION': '核对仓外隔离计划及其字段。',
    'ISOLATION_UNTRUSTED': '由独立审查方重新固定隔离范围和清单。',
    'ISOLATION_ENVIRONMENT': '先准备受信的隔离环境，再执行该行为。',
    'ISOLATION_DEPENDENCY': '补齐该子包的依赖并核对完整清单。',
    'ISOLATION_BOUNDARY': '先查清共享依赖和子包边界，不裁剪必需文件。',
    'ISOLATION_STALE': '重新核对子包与父快照，固定新指纹。',
    'BASIS_UNVERIFIED': '外部依据未固定或映射与规则不一致，未执行。',
    'BEHAVIOR_SCOPE_UNRESOLVED': '核对未映射位置和缺少实际观测的行为。',
    'INVALID_SCOPE': '请核对仓外计划、依据索引及各自的字段。',
    'STALE_SCOPE_PLAN': '计划与当前受测树不符，请重新核对范围。',
    'RUNTIME_RESOURCE_MISSING': '运行时资源在候选包中缺失。核对真实加载路径、生成步骤和裁剪包。',
    'RUNTIME_RESOURCE_UNKNOWN': '不能确定运行资源路径，补查实际打包与条件加载。',
    'RUNTIME_RESOURCE_LIMIT': '资源关系超出静态预算，核对受影响入口的实际资源清单。',
    'ASSERTION_REMOVED': '原测试的断言可能消失。用相同故障验证替代测试仍会失败。',
    'TEST_EARLY_RETURN': '原断言前可能提前退出，核对实际执行与故障敏感性。',
    'UNTRUSTED_TOOL': '解析器不符合受信路径或版本要求。请使用项目外已核对的工具。',
    'BASE_ANALYSIS_GAP': '老版本存在未解析路径，请核对已消失的使用方，不能推断都已迁移。',
    'AMBIGUOUS_IMPORT': '有同名的导入候选，按实际构建路径确认。',
    'GO_JSON_OMIT': '序列化可能省略零值。让旧消费者分别读取零、空值和缺字段。',
    'GO_TOOL_GAP': 'Go 原生解析未完成，核对工具版本与构建条件。',
    'PY_SIGNATURE': '原公开调用签名已改变或消失，请按原位置和关键字参数回放。',
    'PY_MUTABLE_DEFAULT': '默认参数可能跨调用共享状态，连续调用并比较。',
    'PY_SWALLOWED_EXCEPTION': '异常可能被当成正常结果，请模拟失败并核对副作用。',
    'WEB_ZERO_FALLBACK': '默认值可能覆盖合法的零或假值，分别核对零、空值和缺失。',
    'WEB_TEMPLATE_STATIC': '模板只提取了静态线索，需用应用构建和实际界面核对。',
    'WEB_RESOURCE_GAP': '本地页面引用或部署根未解析，请用实际构建结果验证资源加载。',
    'WEB_NATIVE_UNAVAILABLE': '本机原生前端解析不可用，使用项目受信的语法及类型检查。',
    'WEB_COMPILER_REQUIRED': '需要对应的前端编译器，不能凭文本匹配判断语法。',
    'SQL_DESTRUCTIVE': '迁移可能使旧数据不可读。在有历史行的隔离副本中验证升级和恢复。',
    'SQL_CHANGE_REMOVED': '旧 SQL 文件消失，核对迁移历史、替代关系及新安装与已有数据。',
    'SQL_CONSTRAINT': '约束变化，检查旧行、空值、重复值和失败回滚。',
    'SQL_FULL_WRITE': '可能批量修改整张表，请核实影响行数与其他用户的记录。',
    'SQL_DYNAMIC': '查询由运行时生成，请核对实际语句、参数和事务边界。',
    'SQL_PARSE_GAP': 'SQL 方言或结构未能静态核实，改用同版本数据库验证。',
    'REFERENCE_UNVERIFIED': '指定的公开参考无法完整核对，请勿据此修改项目规则。',
    'INVALID_INPUT': '参数组合不成立，请用 --help 核对。',
    'INVALID_POLICY': '规则无效或来自受审目录，请换用独立、已复核的规则。',
    'MERGE_CONFLICT': '存在合并冲突。保留双方意图，解决后重验组合。',
    'SAME_TREE': '两端内容相同，历史差异不是文件冲突；另核对落地记录。',
    'BEHIND_TARGET': '目标有新提交。先看预合并结果，不要直接覆盖。',
    'REMOTE_CACHE': '远端跟踪引用只是缓存，尚未独立核实目标。',
    'WORKTREE_EXCLUDED': '工作区存在未提交修改，本轮只检查提交快照。',
    'INDEX_DIFFERS': '暂存区和当前文件不一致，不能用当前文件替代提交内容。',
    'INDEX_UNCERTAIN': '存在可能漏读的索引项，另核子模块和跳过标记。',
    'EXECUTABLE_CHANGED': '文件执行权限变化，请核对必要性和实际启动入口。',
    'INDEX_CONFLICT': '暂存区仍有冲突，请保全双方修改。',
    'UNSAFE_WORKTREE': '发现链接或非常规文件，未沿用不确定的路径。',
    'DYNAMIC_ACCESS': '动态访问无法静态确认，请按实际输入核对读写。',
    'CONTRACT_SCAN_LIMIT': '有源文件无法完整提取共享契约，请核对下游清单。',
    'AMBIGUOUS_MODULE': '一个文件匹配多个模块，先明确哪一方负责。',
    'PARSE_GAP': '无法可靠读取源文件，请用对应语言的工具检查。',
    'UNSUPPORTED_SOURCE': '尚无此语言的完整依赖分析，请用原生工具核对调用链。',
    'UNRESOLVED_IMPORT': '本地依赖未能解析，请核对移动、删除及构建别名。',
    'POSSIBLE_FORBIDDEN_DEPENDENCY': '发现疑似禁止依赖，请用真实构建图复核。',
    'POSSIBLE_UNAUTHORIZED_WRITE': '发现疑似跨模块写入，请核对运行时所有者。',
    'INVALID_REF': '需要完整提交号或完整分支引用，不能用短名猜测。',
    'NO_COMMON_ANCESTOR': '历史没有共同祖先，先核对仓库来源。',
    'SHALLOW_REPOSITORY': '浅克隆无法证明历史关系，需完整副本。',
    'UNSUPPORTED_TREE_ENTRY': '快照包含符号链接或子模块，需单独核对。',
    'SUBJECT_CHANGED': '版本、工具或规则变化，先前结论失效。',
    'OUT_OF_SCOPE': '改动超出约定范围。拆出无关改动或重新确认。',
    'UNMAPPED_CHANGE': '部分改动没有对应模块，核对改名与遗漏的负责人。',
    'UNAUTHORIZED_WRITE': '新增写入不属于约定模块。改用所有者的入口，复测拒绝时零写入。',
    'FORBIDDEN_DEPENDENCY': '新增依赖穿过禁止的边界。沿调用链移回正确职责。',
    'MULTIPLE_WRITERS': '可能有第二个写入入口。核实对象是否相同及迟到写入。',
    'DUPLICATE_DECISION': '判断结构或条件项相似，不代表语义相同。核对分组、短路顺序和边界输入。',
    'DECISION_DIVERGENCE': '原先相同的阈值有一处仍在使用旧值。核对两处是否应同步变化，或本就是独立规则。',
    'TEST_BEHAVIOR_CHANGED': '原测试或夹具发生变化。对照旧输入、执行路径和断言，独立重放历史故障。',
    'DEPENDENCY_CYCLE': '新依赖形成环，核对变化方向，避免双方读取内部实现。',
    'MIXED_RESPONSIBILITY': '判断、状态修改和外部动作混在一起，检查是否应分开。',
    'RELATED_CONSUMERS': '还有共享字段、接口或声明契约的消费者，补测相邻功能。',
    'BASE_INTERACTION': '主线的新修改与本次影响范围相交，需验证组合。',
    'PEER_CONFLICT': '并行分支间有文本冲突，先协调顺序，不代表当前主线冲突。',
    'PEER_TARGET_CONFLICT': '另一分支与目标冲突，请通知对应维护者；这不是当前候选的冲突。',
    'PEER_OVERLAP': '另一个分支可能影响相同功能，核对双方的保留行为。',
    'SENSITIVE_PATH': '文件类别或名称需专门复核，未展示原值。',
    'SENSITIVE_CONTENT': '变更内容命中隐私规则，请在本地核查，暂停分享。',
    'SENSITIVE_REMOVED': '旧内容已移除，另核查历史与实际外发对象。',
    'UNSAFE_SNAPSHOT': '待执行的完整版本含敏感、不可读或缓存文件，未运行。先准备可审查的隔离副本。',
    'SOURCE_REFERENCE': '识别为源码引用或参数占位；外发仍须单独审查。',
    'RELATION_LIMIT': '调用关系过多，需按模块补齐证据。',
    'RESULT_BYPASS': '原返回路径不再直接使用同一计算结果。用不同来源值从正式入口核实。',
    'PROJECT_BLIND_SPOT': '独立观测能区分故障，但项目测试未发现它。请核对触达和断言。',
    'INVALID_BEHAVIOR': '检查独立规则、三组对照、程序位置和摘要。',
    'BEHAVIOR_STALE': '受测树或观测器已变化，重新核对规则和制品。',
    'ENTRY_NOT_OBSERVED': '项目测试未充分观测相关路径，请用不同输入从正式入口补验。',
    'RULE_UNVERIFIED': '规则依据或运行证据不足；查看分项缺口。',
    'RULE_VIOLATION': '实际操作不符合受保护的业务预期，核对发生差异的步骤。',
    'UNMAPPED_BEHAVIOR': '仍有受影响的代码未绑定业务规则。',
    'OPAQUE_CHANGE': '存在无法按文本检查的变更，请单独核查。',
    'NO_EXECUTION': '未验证运行行为。按项目必测清单核对改动、邻项和拒绝路径。',
    'RUN_NOT_PINNED': '只读检查后，确认独立清单和隔离条件并固定审查指纹。',
    'BASELINE_FAILURE': '目标版本测试已失败，不应直接归因于这次改动。',
    'HEAD_FAILURE': '开发版本在合并前已有测试失败。',
    'INTEGRATION_REGRESSION': '两边各自通过，合在一起失败。先查交界处的约定。',
    'REPEAT_FAILURE': '新初态复测失败，不能用前一轮成功抵消。',
    'INCOMPLETE_RUN': '测试缺项、跳过、环境不完整或快照漂移，不能判通过。',
    'GITHUB_BEHIND': '活跃分支落后，先比对相关改动。',
    'GITHUB_INCOMPLETE': '远端查询不完整，核对权限、网络和查询范围。',
    'GITHUB_STALE': '远端版本或审查记录已变，请重新检查。',
    'GITHUB_APPROVAL_MISSING': '未证实当前提交有合格的独立批准。',
    'GITHUB_CHECK_SOURCE': '未能绑定必需检查的来源和版本。',
    'GITHUB_OVERLAP': '多个 PR 修改相同文件，请协调合并顺序。',
    'GITHUB_CONFLICT': '远端发现冲突，请核对双方修改目的。',
    'GITHUB_DISCUSSION': '存在未解决的审核讨论。',
    'GITHUB_CHECK_UNSUCCESSFUL': '必需检查未成功，查看对应版本的执行记录。',
    'GITHUB_CHANGES_REQUESTED': '尚有要求修改的审核意见。',
    'GITHUB_CROSS_REPO': '来自不同仓库，不能认定为同仓分支。',
    'GITHUB_DRAFT': '草稿还未进入正式合并阶段。',
    'GITHUB_MERGE_UNKNOWN': '尚未确定是否可合并。',
    'GITHUB_PROTECTION': '主线保护规则不完整。',
}


RECOVERY = {
    'STALE': '重新核对版本、规则和工具指纹，再从新初态复测。',
    'RULE_NOT_CONFIRMED': '由需求负责人确认规则和保留行为。',
    'CONFLICTING_EXPECTATIONS': '核对相同输入下有分歧的预期，再执行相关规则。',
    'OBSERVER_INCOMPLETE': '检查观测器回执与步骤，补齐中断的轮次。',
    'OBSERVATION_REQUIRED': '核对指纹和隔离条件后，用独立观测器回放三组输入。',
    'PATH_UNAVAILABLE': '核对受测树中的入口及依赖路径。',
    'UNSAFE_CONTROL': '先核查对照版本的安全边界。',
}


def _next(row):
    gaps = row['gaps']
    if 'STALE' in gaps:
        return RECOVERY['STALE']
    if row['state'] == 'violated':
        return '按实际差异修复后，复测目标、邻项与拒绝路径。'
    for code in gaps:
        if code in ADVICE:
            return ADVICE[code]
    for code in gaps:
        if code in RECOVERY:
            return RECOVERY[code]
    if gaps:
        return '核对故障变体与对照输入，确认同一断言能区分错误。'
    if row['state'] == 'scenario-only':
        return '仅覆盖计划场景；补充独立依据和变更位置映射。'
    return '与项目必测清单和未映射位置交叉复核。'


def finish(result, locations):
    def path(value):
        if (locations and not path_rules(value)
                and re.fullmatch(r'[\w ./+@-]{1,240}', value) and not value.startswith('/')):
            return value
        return 'file-' + hashlib.sha256(value.encode()).hexdigest()[:12]

    def paths(items):
        return [path(value) for value in items]

    findings = result['findings']
    findings.sort(key=lambda row: list(LEVEL).index(row['level']))
    counts = Counter(f['level'] for f in findings)
    exit_code = 1 if counts['block'] else 3 if counts['stale'] else 2 if counts['gap'] else 0
    result.update(status=STATUS[exit_code], counts=dict(counts), authorized=False)
    for item in findings:
        item.setdefault('detail', ADVICE.get(item['code'], '查阅检查范围，补充项目原生证据。'))
        if 'path' in item:
            item['path'] = path(item['path'])
        if 'related' in item:
            item['related'] = paths(item['related'])
    for field in ('changed', 'affected', 'conflicts'):
        result[field] = paths(result[field])
    result['timingLeads'] = paths(result.get('timingLeads', []))
    for field in ('addedEdges', 'removedEdges'):
        result[field] = [paths(edge) for edge in result.get(field, [])]
    outcomes.finish(result, path)
    for row in result['acceptance']['behaviors']:
        row['next'] = _next(row)
    for link in result.get('impactLinks', []) + result.get('relations', []) + result.get('runtimeLinks', []):
        for field in ('source', 'consumer'):
            link[field] = path(link[field])
    for peer in result['peers']:
        for field in ('overlap', 'conflicts'):
            peer[field] = paths(peer[field])
    # Optional pointers are a projection, never an input to the decision.
    if not counts['stale'] and (quality := navigation.summarize(result)):
        result['quality'] = quality
    return exit_code


def render(result, code, as_json):
    if as_json:
        return json.dumps(result, ensure_ascii=False, sort_keys=True)
    history = result.get('history')
    lines = [f"Quality First {result.get('release', result['version'])} · {LABELS[code]}（不代表合并许可）"]
    axes = result['assessment']
    lines.append(f"工程：{axes['engineering']} · 业务：{axes['coverage']} · 答卷：{axes['claims']} · 项目测试：{axes['execution']} · "
                 f"源码隐私：{axes['privacy']} · 外发另核")
    if result.get('scope') == 'git':
        lines.append('预合并测试：' + result['acceptance']['integration']['state'])
    summaries = {row['rule']: row for row in result['acceptance']['behaviors']}
    for rule in result.get('business', {}).get('rules', []):
        row = summaries[rule['id']]
        lines.append(f"  {rule['id']} [{rule['basis']}] {rule['entry']}：补测 {rule['state']} · "
                     f"反例 {'stale' if 'STALE' in row['gaps'] else rule['sensitivity']} · 原测试 {row['projectChallenge']} · "
                     f"缺口 {', '.join(row['gaps']) or '无'}")
        lines.append(f"    下一步：{row['next']}")
        for delta in rule['differences'][:3]:
            lines.append(f"    {delta['case']} 第 {delta['step']} 步 {delta['action']}："
                         f"{delta['channel']}.{delta['field']} 不符（{delta['phase']}）")
    if history:
        lines.append(f"候选独有 {history['ahead']}，落后 {history['behind']}，"
                     + ('内容相同' if history['sameTree'] else '预合并冲突' if not result['tree'] else '预合并无文本冲突'))
    if 'base' in result and result.get('tree'):
        lines.append(f"改动 {result['changedCount']} 个文件，需复核 {result['affectedCount']} 个文件（含改动）。")
    if result.get('scope') == 'worktree':
        lines.append('仅检查当前文件，不含被忽略文件，也不代替暂存区或合并结果。')
    if result.get('intent'):
        lines.append('变更依据：' + result['intent'])
    if result.get('owners'):
        lines.append('建议复核角色：' + '、'.join(result['owners']))
    if result.get('coverage'):
        lines.append('分析范围：' + '、'.join(f"{r['stack']}（{r['engine']} × {r['files']}）" for r in result['coverage']))
    if 'remote' in result:
        remote = result['remote']
        lines.append(f"远端：{len(remote['branches'])} 个分支，{len(remote['pulls'])} 个开放 PR。")
        for branch in remote['branches']:
            if branch['state'] in ('after_merge', 'diverged', 'advanced'):
                lines.append(f"  {branch['sha']}：独有 {branch['ahead']}，落后 {branch['behind']}")
        for pr in remote['pulls']:
            lines.append(f"  PR #{pr['number']} · {pr['state']}，重叠 PR：{pr['overlap'] or '无'}")
    for peer in result['peers']:
        state = '与目标冲突' if peer['targetConflict'] else '与目标可预合并'
        pair = '与当前候选冲突' if not peer['pairTree'] else '与当前候选可预合并'
        lines.append(f"并行 {peer['head'][:12]} · {state}，{pair}，交叉影响 {len(peer['overlap'])} 个文件。")
    if result.get('testDelta'):
        delta = result['testDelta']
        if any(delta.values()):
            lines.append(f"测试文件变化 {delta['touchedTests']} 个；清单增加 {delta['addedCases']} 项，移除 {delta['removedCases']} 项。")
    phases = {'base': '目标', 'head': '候选', 'merged': '合并', 'repeat': '合并复测'}
    for run in result['runs']:
        lines.append(f"{phases[run['phase']]} · {run['status']} · 通过 {run['passed']}，失败 {len(run['failed'])}，"
                     f"跳过 {run['skipped']}，缺少 {run['missing']}，清单外 {run['extra']}")
    grouped = Counter(row['code'] for row in result['findings'])
    first = {}
    for row in result['findings']:
        first.setdefault(row['code'], row)
    for row in list(first.values())[:12]:
        where = row.get('path', '') + (':' + str(row['line']) if row.get('line') else '')
        related = row.get('related', [])[:6]
        if 'relatedLines' in row:
            related = [f'{file}:{line}' for file, line in zip(related, row['relatedLines'][:6], strict=True)]
        chain = ' → '.join([where, *related]).strip(' →')
        n = grouped[row['code']]
        count = f'，共 {n} 处' if n > 1 else ''
        origin = f" · {row['origin']} {row['category']}" if 'origin' in row else ''
        lines.append(f"[{LEVEL[row['level']]}] {row['detail']} {chain} ({row['code']}{origin}{count})")
    if len(result['findings']) > min(12, len(grouped)):
        lines.append('同类只列一处，请用 --json 查看完整清单。')
    if result.get('quality'):
        lines.append('代码质量参考（非判定）：' + '、'.join(item['guide'] for item in result['quality']))
    if result.get('reviewTasks'):
        lines.append('AI 待查（以下不是已执行结果）：')
        for task in result['reviewTasks'][:5]:
            lines.append(f"  {task['stack']}：{task['probe']}")
        if len(result['reviewTasks']) > 5:
            lines.append('  其余技术栈见 --json 的 reviewTasks。')
    for check in result.get('study', []):
        lines.append(f"公开参考 {check['id']} · {check['status']}（仅文件核对）")
    if result.get('subject'):
        lines.append('审查指纹：' + result['subject'])
    return '\n'.join(lines)
