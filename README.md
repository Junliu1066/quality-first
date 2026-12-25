# Quality First

**首批业务定标准，中途按需复核，交付独立验收。开发和资料检索交给你正在使用的 AI。**

四阶段源码入口：[前期定标](skills/quality-first/references/foundation/index.md) · [中期守护](skills/quality-first/references/guardrails/index.md) · [后期验收](skills/quality-first/references/acceptance/index.md) · [长期演进](skills/quality-first/references/learning/index.md) · [多端接入](skills/quality-first/adapters/README.md)。普通开发由项目规范和原生测试守护。下文已制候选与新源码分开核对。

[English](README.en.md) · [快速试用](#快速试用) · [审查自己的项目](#审查自己的项目) · [读懂报告](#读懂报告) · [许可](#许可)

### 工作区新增入口（按需选用）

直接让 Codex 等宿主查阅[工程经验与代码范例](skills/quality-first/references/experience.md)。首批真实业务形成后，让它沿用你的规范或参照[项目标准模板](skills/quality-first/references/QUALITY.md)交你审核。验收以原有工具的真实结果为准。复发时补回归，必要时维护一份[项目经验](skills/quality-first/references/PROJECT-NOTES.md)。阅读无需 Python 或独立索引。

需要补证时才在 `skills/quality-first/` 用 Python 3.11+：`pr/standard.py` 核实授权范围内的客观线索，`scripts/drift.py` 对照已有架构事实，`scripts/verdict.py` 核对独立记录。维护资料用 `python3 -IB scripts/experience.py --audit`。旧查询参数仅供已有调用兼容，检索排名不作为产品验收条件。

Quality First 是一套给 AI 编程助手使用的 [Agent Skill](skills/quality-first/SKILL.md) 和本地命令行工具。你可以从一次未提交的修改、两份源码目录或一条 PR 开始，不必先为整个项目编写规则。

## 1.1.0-rc.1 本地候选：日常开发和项目体检

| 你可以这样说 | 助手应该做什么 |
| --- | --- |
| “修这个问题，做完再复核。” | 日常开发先修复并验证，再从实际差异复核调用者、受影响的旧入口和不应变化的行为。不要求额外复核时不附长报告。 |
| “只看这两支能否合到一起。” | 仍是日常复核。比较两边和隔离预演，必要时核对真实合并提交；不代为合并。 |
| “给整个项目做一次体检。” | 明确要求才检查存量，从关键流程找风险；即使今天没有改动也能检查。列明未检查的部分，不自动重构。 |

从可信源码包根目录可直接运行：

```sh
python3 -IB skills/quality-first/pr/assess.py daily "$repo" --worktree
python3 -IB skills/quality-first/pr/assess.py checkup "$project" --locations
python3 -IB resilience_demo.py
```

前两条只取本地静态线索，不执行项目或批准合并。第三条用离线打印队列演示：保护触发后，没有新任务，谁负责接手？真实环境仍须复验。见[适用范围与回退](docs/v1-1-release.md)、[合并前后、两份导出与报告](skills/quality-first/references/inspection.md)。

## 按需查经验：从用户结果找反例

可以直接对开发助手说：

> Swift 工具提示 CSV 导出成功，但偶尔少最后一行。请只读检查项目里的写入、刷新和成功提示。参考工程经验里的缓冲输出范例，说明怎样证明最后一行确实写入，指出还缺哪些证据。

可对照 Go 的 `encoding/csv.Writer` 和配套 `TestError`。借鉴的是**刷新失败也要传给调用者**。先让表头成功，故意让末行在刷新时被拒写，核对是否仍报成功；正常组逐字节对照。它不证明远端磁盘已经持久化。[复现实验](skills/quality-first/references/transfer.md) · [查来源与许可](docs/sources.md)

内置 **108 个上游、318 个参考点**，包括 274 条导航、42 条固定实现和测试的静态对读、2 条另有本地迁移实验的参照。三类互斥；核读不代表执行了上游测试。没有合适材料就说明缺口。无需数据库、联网或模型密钥。见[历史候选说明](docs/v1-release.md)。

另有 **199 个本地设计的故障对照**，不计入上游数量，也不算实测。例如“Android 转屏后发出两次请求”，可以核对加载任务由谁持有、如何区分界面重建和进程退出。验证必须回到项目代码与实际行为。

预览和结算都减 8 元，可能必须共用优惠判断；运费和优惠碰巧都从 100 元起，却不一定应该共用门槛。告诉助手“只审核本次调整”，它应找出第二个入口、给出能区分两种解释的样例，说明**为什么改或不改**。只读审查不执行重构。

从[经验导航](skills/quality-first/references/experience.md)按问题找规范和先例。报告的 `quality` 提示查证出处，`DECISION_DIVERGENCE` 指向原本相同、后来分开的阈值。它们不是合并指令，不改变业务判定。既要检查漏改，也要避免为了重复数或行数增加抽象。参见[解耦实例](skills/quality-first/references/architecture.md)及[历史三组维护成本对照](docs/quality-trial.md)。

高风险核验请按[严格模式](skills/quality-first/references/pr.md)执行。`release` 与 `build` 标识本次检查器，默认 `version` 是旧版兼容协议；业务范围读 `assessment.coverage` 而非单个 verified。参见[四组首答对比](docs/trials.md)、[原测试保护、打包和回退](docs/candidate.md)。

写前先选同项目实现和对应测试，说明哪些限制不能照搬。已有代码可以直接审核。只读初筛加 `--json --brief`；查漏用 `--json --sites`，再把变化关联到独立确认的规则和实际观测。见[审核参数与范围](skills/quality-first/references/pr.md)。

两个规则可以对同一组结果提出不同强度的先后要求。没有矛盾时分别核验；约束成环则列出争议，不按规则数量投票。某个子包能运行不代表整个组合已验；受信子包验证的环境前提见[组合行为](skills/quality-first/references/system.md)。工作区、导出目录以及旧主线上的结果都不能替代最新集成树复验。

**离线比较三组首答。** `python3 -IB paired.py --trials FILE --trials-sha256 SHA256` 读取由独立评估者冻结的 JSON。`arms` 数组依次为原生、上版、候选，每组含不同的 `version` 摘要、相同的 `conditions` 摘要和非空 `items`。每行包含唯一 `id`、题面摘要 `workload`、`phase`（`first`、`change`、`merge`、`audit`）、布尔值 `highRisk`、`correct`、`falsePositive`、`unsafePass` 和非负整数或 `null` 的 `elapsedMs`、`tokens`、`rework`。摘要均为小写 SHA-256。追加需求另设行，不拿第二次的结果覆盖首版。

仅比较同题同阶段，成本只统计双方都有记录的题目。缺测不填零；`losses`、`highRiskLosses` 和 `unsafePass` 必须单看。评分器不运行答卷，不能证明评分来源、保护措施或授权。退出 0 只表示成功汇总。

## 测试全绿，为什么用户还是看到 4？

用户把数量从 `4` 改成 `0`。数据库里已经是 `0`，重新打开时却仍然显示 `4`。读取代码用 `current or previous` 选择结果，把合法的零当成了没有数据。

原测试确实调用了这个函数，但只测了 `4 → 4`。无论函数返回新值还是旧值，断言都成立。

| 操作 | 错误版 | 修复版 |
|---|---|---|
| 运行原项目测试 | 四轮均通过 | 四轮均通过 |
| 保存 `0`，独立读回数据库 | `0` | `0` |
| 从应用入口读取，再重新打开 | 两次都是 `4` | 两次都是 `0` |
| 操作另一个对象 | 仍为 `6` | 仍为 `6` |
| 无权限时尝试写入 | 没有写入 | 没有写入 |

现在再把修复版临时改成**总是返回旧值**。原测试仍然通过，独立观测却能准确指出错误。这样就能区分两个问题：这次修改有没有修好？已有测试能不能防止它再次发生？

## 快速试用

在 macOS 或 Linux 上准备 Python 3.11+、SQLite 支持和 `/usr/bin/git`（建议 Git 2.38+）。从包含本页的版本下载源码并解压，在仓库根目录运行：

```sh
python3 -IB behavior_demo.py
```

[演练程序](behavior_demo.py)只使用自己创建的临时 Git 仓库、合成数据和 SQLite 数据库，不需要模型密钥或第三方 Python 包。预期看到：

```text
项目原有测试 4 × MATCH · 业务 violated · 独立对照 distinguished · 项目变异挑战 not-run
项目原有测试 4 × MATCH · 业务 verified · 独立对照 distinguished · 项目变异挑战 survived
```

- `distinguished`：独立观测准确识别了指定错误，正常和拒绝对照没有被误伤。
- `survived`：原测试运行到了故障位置，却没有报错。应补一个新旧值不同的用例。
- `verified`：仅表示受保护计划中的场景通过了验证，不代表整套应用可以发布。

这里的正确答案来自示例约定。换成已签署的合同，归档页可能**必须保留旧版**，编辑页才应显示新版。Quality First 允许分别定义两个入口的预期。

## 审查自己的项目

### 交给 AI 编程助手

先独立校验包摘要。技能包解压后使用整个 `quality-first/`，源码包则选 [skills/quality-first](skills/quality-first)。在新的独立目录试用，不覆盖旧版；也可以让助手直接阅读 [SKILL.md](skills/quality-first/SKILL.md)。首次开启新会话，核对实际加载的版本。第一次可以这样说：

> 用 Quality First 只读审查这次修改。从用户操作开始，找到决定结果的代码和其他读取同一数据的入口。挑一个能让错误实现露馅的输入，再检查一个相邻正常场景和一个应拒绝的操作。告诉我原测试发现了什么、你另外验证了什么、哪些还不知道。不要修改项目或提交代码。

助手负责从需求、示例和已确认的历史约定中提取规则。工具负责追踪改动、记录执行范围、比对实际结果。**单独运行命令行不会启动 AI，也不会自动理解产品需求。**

确认规则 → 构造反例 → 实测故障版与当前版 → 核对相邻行为和副作用。

### 直接运行只读检查

从独立、可信的 Quality First 源码目录运行。将 `R` 换成项目绝对路径，按需要选择一条命令：

```sh
QF="$PWD/skills/quality-first"
R=/path/to/project

# 对比 HEAD 和当前工作区，包含未被忽略的新文件
python3 -IB "$QF/pr/review.py" "$R" --worktree --locations

# 比较两份独立导出目录，不需要 Git 历史
python3 -IB "$QF/pr/review.py" /path/to/new --before /path/to/old --json

# 在完整本地仓库模拟候选分支与目标分支的合并
python3 -IB "$QF/pr/review.py" "$R" --base refs/heads/main --head HEAD --json
```

默认不联网、不切换分支、不改索引、不执行被审项目。`--locations` 会显示符合条件的相对路径，仅供本地定位。工作区检查不等于检查暂存区；本地分支也不代表远端最新状态。更多选项见 [PR 审查指南](skills/quality-first/references/pr.md)。

## 读懂报告

先看 `assessment`，再看需要补证的 `obligations`。例如，独立观测证明某条业务规则成立，但动态调用尚未查清、项目原测试也没有运行时，报告可以同时包含：

```json
{
  "business": "verified",
  "engineering": "unknown",
  "execution": "not-run",
  "privacy": "no-signal",
  "outbound": "not-checked"
}
```

此时整体仍是 `UNVERIFIED`。同样，隐私阻断也不能当成发现了业务错误。

| 想知道什么 | 看哪里 |
|---|---|
| 谁可能受影响？ | `relations` 分版本列出上游和调用者；`impactLinks` 解释为什么某个文件被纳入检查。静态关联不证明实际调用。 |
| 原测试执行到了哪里？ | `obligations[].projectReach` 与 `missingSites`。逐行观测目前限受管 Python 测试方法的当前线程。 |
| 哪一步违反了约定？ | `business.rules[].differences` 标出场景、步骤、通道和字段。没有独立业务证据时为 `unknown`。 |
| 测试能抓住这个错误吗？ | 比较独立观测的 `sensitivity` 与原项目的 `projectChallenge`。变体运行失败还要核对具体错因。 |
| 风险是这次引入的吗？ | `findings` 区分来源和类别。源码中的引用、参数占位与内嵌值分别处理，真正的外发内容另查。 |

[审查命令](skills/quality-first/pr/review.py)的退出码：`0 SCOPED_CHECK` 指定范围完成；`1 BLOCK` 存在阻断；`2 UNVERIFIED` 缺少证据；`3 STALE` 对象已变化。阻断与其他问题可同时存在。退出码不授予合并、发布或外发许可。

## 从静态线索到实际验证

**合计正确，逐项也正确吗？** 运行 `python3 -IB system_demo.py`。两个对象交换目的地，次数不变，观察器仍能指出 `trace.x` 与 `trace.y`。合法换序通过；如果只用少发一次的故障作对照，结果保持未知。新版[组合审核](skills/quality-first/references/system.md)还会从 `runtimeLinks` 反查运行资源、用 `timingLeads` 提示共享状态和时序验证。静态线索不等于发现业务错误。

| 遇到的情况 | 下一步 |
|---|---|
| 两个分支各自正常，合在一起出错 | [固定测试清单](skills/quality-first/references/native.md)，分别检查基线、候选及两次干净的合并结果。 |
| 保存成功，页面或导出文件却是旧值 | [反查读写入口](skills/quality-first/references/discovery.md)，分别核对[界面、接口与存储](skills/quality-first/references/surfaces.md)。 |
| 单步正确，重复、取消或换序后出错 | 用 [状态序列生成器](skills/quality-first/pr/explore.py) 从已确认的状态模型生成草案，再按[逐步验证指南](skills/quality-first/references/behavior.md)实跑。 |
| 项目原测试一直通过 | 在隔离副本中用[故障对照](skills/quality-first/references/proof.md)验证同一断言，确认它不是因为启动失败而报错。 |
| 遇到陌生技术 | 查[固定版本的实现与测试](skills/quality-first/references/catalog.md)，再按[学习指南](skills/quality-first/references/learning.md)设计本项目的反例。 |

Go、Python、JS/TS、Vue、HTML/CSS 和 SQL 的分析深度不同。Java、Kotlin、Swift 提供包、类型和调用关系的词法线索，不能替代编译器、动态分派验证或设备实测。详见[跨语言取证](skills/quality-first/references/stacks.md)与 [Android 验证](skills/quality-first/references/android.md)。

> **运行代码之前**：`--managed` 会执行项目测试，`--exercise` 会运行外部观测器及其受测入口。只对已审代码，在禁网、无凭据、限资源的隔离环境中使用。计划与观测器由候选之外的可信方保护。临时目录不是沙箱。`--study` 则是独立的可选联网操作。

## 更多可复现实验

以下命令从仓库根目录运行。演练会故意触发错误，请同时核对错误版与正常对照。

| 命令 | 验证内容 |
|---|---|
| `python3 -IB schedule_demo.py` | 两轮实际异步屏障，比较共享与分离实例、旧结果覆盖和过度丢弃；用独立进程核实 SQLite 提交、回滚和异常退出。 |
| `python3 -IB paired.py --demo` | 按故障族比较两份固定报告；新增命中不能抵销旧能力退化。正式输入格式见 `--help`。 |
| `python3 -IB stack_demo.py --native` | SQLite → Go → JS 和 Python：零值是否在序列化时丢失。需 Go 和 Node；去掉 `--native` 可只看静态线索。 |
| `python3 -IB pr_demo.py` | 两个分支合并后出现类型冲突，以及越权写入。 |
| `python3 -IB live_demo.py` | 浏览器、接口与数据库联调。需 Chrome、Node 和 Playwright。 |
| `python3 -IB proof_demo.py` | 重复写入、权限拒绝、跨对象误伤与无关失败。 |
| `python3 -ISB skills/quality-first/examples/migration.py` | 升级、回退及事务失败后，逐行验证零值、空值和其他表。 |
| `python3 -IB assessment.py --demo` | 用故意混合的对错答案演示漏检、误报和错误归因，不是准确率基准。 |
| `python3 -IB verify.py` | 对照[具名清单](cases.txt)检查工具自身的测试是否全部完成；跳过、重复和漏跑均不能通过。全套包含本地 Node 运行测试（实测 Node 24）。 |
| `python3 -IB verify_parallel.py --workers 10` | 可选的 POSIX 并行复验。每个工作进程核对全量发现，只执行分配的完整模块。默认总预算 120 秒；超时失败，不替代原串行校验或 CI。 |

[架构审查](skills/quality-first/references/architecture.md) · [项目记忆（可选）](skills/quality-first/references/memory.md) · [数据保护与出站检查](skills/quality-first/references/privacy.md) · [版本核对与回退](skills/quality-first/references/release.md) · [仓库 CI](.github/workflows/quality.yml)

## 许可

本项目公开源码，**不采用开源许可证**。本版本适用 [Quality First 个人非商业学习与研究许可协议 1.0](LICENSE)。自然人可在私有环境中为本人非商业学习、研究和实验运行及修改。组织使用、商业 AI 训练或服务、付费工作及再分发须另获事先书面授权。欢迎分享[原仓库链接](https://github.com/Junliu1066/quality-first)。[历史版本](https://github.com/Junliu1066/quality-first/releases)以随附许可为准，既有 MIT 授权不受影响。
