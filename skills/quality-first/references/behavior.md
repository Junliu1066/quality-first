---
title: 从已确认要求到用户实际结果
category: runbook
tags: [behavior, state, coverage, mutation, evidence]
---
# 审核一条用户要求

你是阅读代码和需求的宿主 AI。用户不必先填配置表。先做只读调查，再从已获授权的隔离环境获取事实。没有业务依据时不能从代码、项目测试或网上资料推导出“已经确认”。

## 无配置的起点

1. 对每个受影响结果建立本轮临时卡：**规则编号和版本｜来源及有效期｜主体与对象身份｜前置条件｜动作顺序｜哪个入口应读哪个版本｜各步应变/不变项｜禁止副作用｜最终观察点**。先看用户的当前约定与生效契约，再核对历史保留行为；冲突只挂起相应条目。除非用户授权，不持久化。
2. 用 [PR 入口](pr.md) 获取 `--json --locations`，仅在本地使用路径。从 `obligations` 中的变动与消费者出发，分别读 `relations` 的上下游、`impactLinks` 的见证边和真实构建入口。把丢弃返回值、缓存选择、旧视图、失败兜底列为假设。按对象、租户、时间和版本核对键，**同名只扩大调查，不认定相同**。静态工具并不自动理解自然语言。缺少语义分析也要按[跨栈指南](stacks.md)继续查证。
3. 先固定输入与独立期望，再看运行结果。用有差异的两份候选数据，让选错来源必然可见；加相同值的正常对照。分别验证合法零、缺失、空、加载中、不适用、失败或无权限。分开记录状态、值和类型。核对所有受影响明细的身份与值；不只比合计。查取消、重复、重开、切主体、打断、恢复、两个请求反序完成等适用操作。不要凭空要求不同顺序等价。并发实测用可控起止信号，不能用顺序重试冒充。
4. 对最可能推翻结论的假设做最小实验。**真实产品应从正式入口取证**：数据层、接口、用户最终看到的页面、文件或调用结果分别核实。真实跨端必须另做[旁证](surfaces.md)；没有设备不能用主机测试替代。若无受信适配器，在已有授权下用原生入口、单独设计的黑盒探测及独立读回补验；明确是 AI 设计的补测，不能当成工具静态检出。先确认实际加载的模块和构建，保留旧失败及原始证据。
5. 按 `assessment` 分列 **工程、源码隐私、项目测试、业务、外发**。每条要求输出 **依据 → 步骤及预期 → 实际 → 发现来源 → 仍未知 → 最小下一步**。只有相同受审对象与规则版本的材料能合并。未取证的 `pending`、计划草案、`evidence-linked` 都不是批准。完成一个已证目标不能顺带关闭其他入口或本轮未知项。

|容易误判的结论|正确动作|
|---|---|
|每个视图都与同一数字匹配|分别确认当前、快照、派生、延迟生效等关系，写不同预期。|
|测试走了那行，肯定发现问题|同一测试挑战错版，并用区分性样例检查正式输出。|
|拦截了，所以业务错误已发现|分开记录隐私与业务。缺少执行证据时业务仍为 `unknown`。|
|之后补的断言已失败，算旧套件检出|记录首次发现者、独立复现者和补测时间。不要改写首轮结果。|

## 读懂实际测试范围

涉及逐对象效果、时序或共享实例时，使用[组合审核](system.md)的 `schema:2`。原 `schema:1` 严格比较有序列表，不推断未声明的对象身份。受管 Node 增加套件级 `suite-observed`，不能据此指认某个用例或声称断言有效。

`coverage` 是**分析器**范围。`--managed` 的 Python 审查另在测试方法执行期间收集当前线程的项目行号，不将导入时模块顶层、测试前后夹具、其他线程、子进程算入。`obligations[].projectReach` 报告合并和复测的观测：`unknown` 不足以判断；`not-observed` 没看到该文件；`partial` 两轮或变更点不齐；`file-only` 文件有执行但没看到变更点；`file-observed` 看到了文件中的执行，没有可比点；`line-observed` 两轮均看到列入计算的变更点。`changedSites`、两轮未共同触达的 `missingSites`、去重用例数 `testCount` 和匿名 `hits` 只覆盖部分语句，明细各最多 32 条，数量超出有截断标志。不能据此确认特定分支、断言或最终结果。Go 和 Node 的具名测试结果不冒充逐行追踪。

## 高风险：实跑三类对照

**信任条件**：计划与独立观测器在候选之外，由审查方保护和复核。仅在已核实代码、禁网、无凭据、限资源且无生产副作用的隔离环境使用 `--exercise`。该选项会运行观测程序，它可能运行受审代码。临时目录不是沙箱；摘要不证明作者身份或程序诚实。模型只提供数据和假设，不运行未经审查的命令、下载脚本或候选自带观察程序。不使用实际用户记录。每个动作均可在独立合成环境中安全重放才允许执行。

从独立 Skill 目录运行。`OLD`、`NEW` 是两份静止导出；也可换成本地提交比较 `"$R" --base "$BASE" --head "$HEAD_SHA"`。工作区模式只读，不能补做受管执行。首次从 `tree` 获取待测树 ID；外部计划和观测器锁定后，再从第二次报告取 `subject`，由操作员核对后作为第三次的 `PIN`。静态返回 2 很常见，先读缺口。

```sh
python3 -IB pr/review.py "$NEW" --before "$OLD" --json
python3 -IB pr/review.py "$NEW" --before "$OLD" --behavior "$PLAN" --observer "$OBSERVER" --json
python3 -IB pr/review.py "$NEW" --before "$OLD" --behavior "$PLAN" --observer "$OBSERVER" --exercise --expect "$PIN" --json
```

实际执行前会检查待运行的完整快照，包括未改动的文件；受管项目清单还会检查旧版和分支版。私有路径、不可检查的二进制、缓存字节码或敏感内容会阻止执行。先准备独立洁净副本并重新固定指纹，不要过滤真实影响或改写旧版来获取通过。

计划精确结构为 `{schema:1, tree, observer, rules:[...]}`，`observer` 为外部 Python 观测器字节 SHA-256。`rules` 为 1–16 条独立规则；每条有 `id`、`basis`（脱敏来源版本号）、`source`（`user`、`contract` 或经核实的 `precedent`；`inferred`、`conflict`、`unknown` 不执行）、`entry`（正式入口文件）、`covers`（调查涉及的相对文件列表）、`fault`、`cases`。不要把 `covers` 当执行记录。入口与实际反证位置以外的文件不凭声明判为已证。相同入口和输入历史若要求同一字段有不同的值或类型，受影响规则均不执行。显式初始化动作应包含能区分初态的参数。

- **选择来源时**，在规则上加 `"selection":{"wanted":"newer","other":"earlier","channel":"output","field":"value"}`。每个目标都要有一次该坐标的差异；独立预期须等于 `input.newer`、指定故障等于 `input.earlier`，二者类型或值不同。未声明时 `scope=declared-scenarios` 仅证具体样例，不证明选择了哪个来源。多个实参同时等于目标预期可能产生 `NO_INPUT_CONTRAST`，这是保守缺证而非业务错误。用不同输入补证，不要靠改名绕过。

- `fault` 二选一：`{"op":"baseline","path":"lib.py"}`，仅将指定文件换为旧版，其他文件仍用新版；或 `{"op":"return-argument","path":"lib.py","line":4,"argument":"previous"}`，在隔离副本将指定 Python 单行返回表达式改为当前函数已有的参数。先确认这只制造一个目标差异。禁止改测试或策略来制造失败。没有可比故障时保留缺证。
- `cases` 以脱敏 ID 为键，每项有 `role`、`steps`。至少有 `target`、`neighbor`、`negative` 三种不同动作/输入，每条规则 3–16 例、每例 1–48 步，全计划最多 64 例。步骤有 `action`、`input`（非空标量字典）、`expect`（通道 → 业务键 → 严格标量）和 `effects`（实际效果的有序 ID 列表，可重复，空数组表示禁止）。通道可用 `output`、`visible`、`response`、`storage`、`event`、`state`、`file`、`device`。对象 ID 和状态可作为键的一部分。值用整数、布尔、字符串、null，不用浮点金额或通过标记。目标至少一步指定 `fault` 作为预期的差异子集，或 `faultEffects` 给出错误版的完整效果序列。其他所有观测必须不变。
- 受信 Python 观测器每例从新目录启动，以标准输入接收 `{run,root,entry,steps:[{ticket,action,input}]}`，无期望、角色或错误版标记。实际执行后写标准输出 `{run,events:[{ticket,action,entry,observed,effects}]}`，`entry` 是实际加载的入口文件字节 SHA-256，`observed` 与 `expect` 同形。按原顺序逐步返回，不可用请求值代替实测。独立检查所有写入、其他对象与意外事件。进程限时 15 秒、回包限 1 MiB；退出异常、缺步骤、版本不符、回放或字段不全均不能通过。不能单凭一个观察程序证明制品来源和旁证独立性。
- `sensitivity=distinguished` 表示指定错版准确命中目标且未错伤对照；`wrong-fault` 和 `survived` 不能证明区分力。当前版任一有效观测不符记 `violated`，完整两轮和准确反例方可 `verified`。默认报告差异位置和类型，不外发真实读数。证据不全时列 `gaps`。可在提交模式同时提供外部 `--policy` 和 `--managed`：四轮均匹配时，针对可用的 Python 返回值变体额外复跑项目清单。`projectChallenge` 为 `survived`（触达仍绿）、`not-observed`（未观察到）、`failed-on-variant`（相关测试失败，仍要核实具体错因）、`unknown` 或 `not-run`。原生用例与独立观测分别计。

已独立确认的不符不会被后续缺步抹掉。每条规则的 `differenceCount` 是已见差异数，`differences` 最多 512 项；`differencesTruncated` 或 `OBSERVER_INCOMPLETE` 出现时，虽须保留已见违反，不能把部分坐标送去作精确评分。评测中 `mapped` 表示建立映射，`coverage` 表示能明确判定，二者都不是代码覆盖率。

## 仅验证已独立导出的子包

父树中一个前端依赖缺失，不等于所有行为都能拆开验证。先看[组合审核的隔离判据](system.md)。只检查两版静止导出，不用于 Git、工作树、受管测试或原生深度解析。把两份**完整父导出**与两份**完整子包导出**放在四个互不重叠的真实目录。子包保留父树相对路径，例如 `api/panel.py`，不能只取入口、删掉未改文件或重设执行位。用两次普通双导出检查分别取得两组 `base`、`tree`。位置、行为计划、依据索引仍绑定完整父树；每条规则的入口、覆盖文件及反证路径须在同一子包内。

审查方在四个目录之外独立保护下列 JSON。`parentBase,parentTree,scopeBase,scopeTree` 分别填父、子两次检查的旧新树摘要；`basis` 填受信依据索引的文件 SHA-256，`policy` 填独立策略文件 SHA-256，无策略用 null。`dependencies.before/after` 逐文件列出各版本直接依赖，没有也保留空列表；不能证明没有共享依赖时不要填空。首版仅接受一个完整顶层纯 Python 包，限函数定义、赋值、分支、返回、简单容器与算术比较等可检查的子集。两版任何文件含导入（含相对导入）、调用、属性访问、装饰器等未支持语法或非 Python 文件均不执行。需要这些能力时回到完整环境核验，不删减源码。条件必须对应真实、经独立检查的执行环境。

两版顶层包名必须为规范化的 Python 标识符，不得与标准库模块同名（不区分大小写）。包根及包含模块的各级子目录都须有 `__init__.py`，不允许靠外部命名空间拼包。

```json
{"package":"api","parentBase":"父旧摘要","parentTree":"父新摘要","scopeBase":"子旧摘要","scopeTree":"子新摘要","basis":"索引摘要","policy":null,"environment":"offline-11","conditions":{"offline":true,"synthetic":true,"credentialFree":true,"bounded":true},"dependencies":{"before":{"api/__init__.py":[],"api/panel.py":[]},"after":{"api/__init__.py":[],"api/panel.py":[]},"shared":[]}}
```

由外部审查方或 CI 在模型权限之外预置 `QF_TRUSTED_ISOLATION_SHA256`（上述清单原始字节 SHA-256）、`QF_TRUSTED_BASIS_SHA256`（独立依据索引固定摘要）和 `QF_ISOLATION_ENVIRONMENT`（当前隔离环境 ID，须与清单一致）。这些值是信任前提，不证明环境本身已禁网或观察者诚实。模型不能按候选内容自行重算并授权；不得访问真实数据、联网或操作生产。以下命令先只读，审查方核对 `subject` 后才可在同一隔离条件下追加 `--exercise --expect "$PIN"`。

```sh
python3 -IB pr/review.py "$NEW" --before "$OLD" --json \
  --scope-before "$SUB_OLD" --scope-after "$SUB_NEW" --isolation-plan "$ISOLATION" \
  --scope-plan "$SCOPE" --basis-index "$INDEX" --behavior "$PLAN" --observer "$OBSERVER"
```

`isolated` 逐项列 `behaviorId,parentTree,scopeTree,state,blockedBy`。`verified` 仅指该子包内指定行为，不能替代父包、历史必测或集成结果。即使没有其他缺口，`ISOLATED_ONLY` 仍保持整体待核实；真实违反照常阻断。父树、子包、规则、工具或外部条件漂移后不得沿用之前的验证。

## 从状态模型生成可审查的操作

由助手把已确认的有限状态和边界输入整理成私有合成模型。用 `python3 -IB pr/explore.py "$MODEL"` 生成 `cases` 草案。0 只代表三类齐全，2 表示缺口或无效。检查 `gaps`、`truncated` 和角色语义后，再独立确定哪些放入保护计划。将开始、完成、重试、取消建为独立动作可以调查交错时序；真实并发仍须实际调度。

```json
{
  "schema":1,"initial":"open","states":["open","held","closed"],"maxDepth":3,
  "transitions":[
    {"from":"open","to":"held","action":"hold","input":{"n":2},"expect":{"storage":{"units":2}},"effects":["reserve"]},
    {"from":"held","to":"closed","action":"release","input":{"n":2},"expect":{"storage":{"units":0}},"effects":["release"],"fault":{"storage":{"units":2}}},
    {"from":"open","to":"closed","action":"inspect","role":"neighbor","input":{"n":1},"expect":{"storage":{"units":0}},"effects":[]},
    {"from":"open","to":"closed","action":"hold","role":"negative","input":{"n":-1},"expect":{"storage":{"units":0}},"effects":[]}
  ]
}
```

每条边须有独立预期，`from/to` 决定前置状态与后继状态。无 `role` 无故障是前置步骤。可用 `distinguish` 指定 `{channel,field}`，副作用选 `effects/sequence`。默认深度 4、最大 12；最多 128 状态、256 转移、4096 次访问、16 条草案。只生成有依据的合法路径，不承诺穷尽所有输入。

## 可核对的学习依据

以下是方法参考，不是项目验收标准；只读固定版本，不复制上游代码，不自动安装依赖。

|上游实现与测试|借鉴与限制|
|---|---|
|[Hypothesis 6.131.9](https://github.com/HypothesisWorks/hypothesis/blob/0c6ac59c098260764bef7be6172ef26c6092c0c2/hypothesis-python/src/hypothesis/stateful.py#L229) / [测试](https://github.com/HypothesisWorks/hypothesis/blob/0c6ac59c098260764bef7be6172ef26c6092c0c2/hypothesis-python/tests/cover/test_stateful.py#L65)|前置条件和逐步不变量；工具用明确的有限图，非随机性质验证。仓库许可按具体组件另核。|
|[fast-check 4.1.1](https://github.com/dubzzz/fast-check/blob/0c99b1eddbd57cdddc8dc11be12f436bf22aa803/packages/fast-check/src/arbitrary/_internals/CommandsArbitrary.ts#L24) / [测试](https://github.com/dubzzz/fast-check/blob/0c99b1eddbd57cdddc8dc11be12f436bf22aa803/packages/fast-check/test/e2e/model/CommandsArbitrary.spec.ts#L16) · MIT|按顺序保留短见证，不声称实现了任意失败的最小化。|
|[coverage.py 7.8.2](https://github.com/nedbat/coveragepy/blob/51ab2e503faebf7b302850f0b0329103f0efd1f4/coverage/context.py#L14) / [测试](https://github.com/nedbat/coveragepy/blob/51ab2e503faebf7b302850f0b0329103f0efd1f4/tests/test_context.py#L26) · Apache-2.0|执行归属按测试上下文区分，命中语句不是断言证明。|
|[StrykerJS 9.0.1](https://github.com/stryker-mutator/stryker-js/blob/366b0351be4c9f4c68cd85ddf8935bafd3f2380f/packages/core/src/mutants/mutant-test-planner.ts#L79) / [测试](https://github.com/stryker-mutator/stryker-js/blob/366b0351be4c9f4c68cd85ddf8935bafd3f2380f/packages/core/test/unit/mutants/mutant-test-planner.spec.ts#L132) · Apache-2.0|区分缺覆盖和已触达但存活；不据此自动删减项目必测项。|
