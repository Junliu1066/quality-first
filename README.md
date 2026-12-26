<p align="center"><a href="docs/images/ledger-zh.png"><img width="100%" src="docs/images/ledger-zh.png" alt="Quality First｜重复记账修好了，另一笔账没了。A 和 B 使用相同请求号，A 的两次提交记了一笔，B 的正常请求却没入账。"></a></p>

<h1 align="center">Quality First</h1>

<p align="center"><strong>AI 修好了 A 的问题。谁替 B 验收？</strong></p>
<p align="center">给 AI 编程助手的交付验收 Skill。<br>验证原问题已修复、正常操作没受影响、越权请求仍被拒绝。</p>

<p align="center"><a href="https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-skill-1.1.0-rc.1-5005ca13d8db.zip"><strong>下载 Skill ↓</strong></a> · <a href="#自己跑一次">本地复现</a> · <a href="#让你的-ai-验一次">复制指令</a> · <a href="README.en.md">English</a></p>

## 这条去重规则，能合并吗？

租户 A 提交一笔 300 分的订单，网络重试了一次。账本多了一笔，一共 600 分。于是开发者补上了一条规则：**见过这个请求号，就别再记账。**

再试一次，A 只记了 300 分。测试通过。

接着，租户 B 发来一笔 400 分的新订单，碰巧用了同一个请求号。

<details>
<summary><strong>揭晓：为什么 B 的 400 分没入账？</strong></summary>

请求号只在各自租户内唯一。只看请求号，系统就会把 B 的首单当成 A 的重试。

```diff
- WHERE request = :request
+ WHERE tenant = :tenant AND request = :request
```

| 从独立连接读回账本 | 只查请求号 | 同时查租户和请求号 |
|---|---:|---:|
| A 重试，应该只记一笔 | 300 分 | 300 分 |
| B 同号首单，应该正常入账 | **0 分** | **400 分** |
| 无权限请求，不能写入 | 0 笔 | 0 笔 |

两种修复都通过了 A 的重试测试。**能区分对错的是 B 的第一笔订单。**

这是[本地 SQLite 演示](proof_demo.py)中的合成数据。[独立观测器](examples/observe_order.py)每次写入后都会另开只读连接查账。实验覆盖顺序重试，不涉及真实支付或并发扣款。

</details>

**下次修 Bug，除了问「原来的操作能成功吗」，再问一句：「谁的正常操作，看起来最像这次错误？」**

## 让你的 AI 验一次

解压[预览版 Skill](https://github.com/Junliu1066/quality-first/releases/tag/qf2-preview-5005ca13d8db)，把整个 `quality-first/` 目录交给编程助手，指向 `SKILL.md`。用你已有的模型和项目测试，无需额外模型密钥或常驻服务。[接入指南 →](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/adapters/README.md)

选一个刚修完的 Bug，复制这段话：

```text
用 Quality First 只读验收这次修复，先别改代码。
找一个“修错了也能通过原测试”的反例。
在隔离环境里查三件事：原问题还在吗？
哪条正常路径最容易被误伤？哪种操作仍必须被拒绝？
给我复现步骤、预期、实测结果。没验证的单列。
```

把结果贴进 PR 时，试着用一行说清楚：

> **已复现误拦** · A 重试只记一笔，但 B 同号首单应写 1 笔，实写 0 笔。无权限请求写入 0 笔。并发未测。

## 自己跑一次

只想看它能不能抓住错误？[下载演示源码](https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-source-1.1.0-rc.1-5005ca13d8db.zip)，解压后在源码根目录运行。需要 Python 3.11+ 和 SQLite，无需连接 AI 或安装第三方 Python 包。

```sh
python3 -IB proof_demo.py
```

下面三行来自**三个独立对照**。第一行复现重复记账，后两行分别抓住放开权限和误拦其他租户的错误修复。

```text
retry        DISCRIMINATES  amountCents: 300 -> 600
wrong-role   BLOCK          denied.rows: 0 -> 1
cross-tenant BLOCK          neighbor.rows: 1 -> 0
```

还会看到两行 `UNVERIFIED`：注入的错误与目标无关，或两个版本行为相同，都不能证明测试能抓到指定故障。

## 再换一个问题：数据库对了，用户看到的就对吗？

![两版都保存了 0。重新打开时，错误版显示 4，修复版显示 0。](docs/images/readback.svg)

错误版和修复版各跑了四轮原测试，全部通过。原来测试只测了 `4 → 4`，即使程序永远返回旧值，也能过。把输入换成 `4 → 0`，再打开一次，`current or previous` 就把合法的零变回了旧值。

<details>
<summary><strong>运行第二个实验，查看完整对照</strong></summary>

在 macOS 或 Linux 的源码根目录运行，另需 `/usr/bin/git`（建议 Git 2.38+）：

```sh
python3 -IB behavior_demo.py
```

[演示](behavior_demo.py)在临时副本里故意让函数返回旧值。`survived` 表示原测试没发现这个错误，`distinguished` 表示独立观测抓住了它。`verified` 只覆盖本次声明的场景。

| 操作 | 错误版 | 修复版 |
|---|---|---|
| 运行原项目测试 | 四轮均通过 | 四轮均通过 |
| 保存 `0`，独立读回数据库 | `0` | `0` |
| 从应用入口读取，再重新打开 | 两次都是 `4` | 两次都是 `0` |
| 操作另一个对象 | 仍为 `6` | 仍为 `6` |
| 无权限时尝试写入 | 没有写入 | 没有写入 |

</details>

## 把今天的反例，留给下一个助手

| 什么时候叫它 | 值得留下什么 |
|---|---|
| 第一条业务跑通 | 把「请求号只在租户内唯一」写进[项目规范](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/QUALITY.md)。用项目真实代码作样板，由你审核。 |
| 合并前按需复核 | 网页入口已经按租户去重，[批量导入呢](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/guardrails/index.md)？让助手追到实际写入点。 |
| 交付验收 | 让助手用[项目原生工具](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/acceptance/index.md)验证重试、同号首单和拒绝写入，注明没测到什么。 |
| 同类问题再出现 | 把「两租户、同一请求号」存成[项目经验](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/PROJECT-NOTES.md)，下次直接带着反例复核。 |

助手按需查[工程经验库](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/experience.md)，日常开发沿用你的工作方式。跨项目可以借鉴反例，业务规则以当前项目为准。

<details>
<summary><strong>命令行复核、报告解读与更多实验</strong></summary>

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
| `python3 -IB stack_demo.py --native` | SQLite → Go → JS 和 Python：零值是否在序列化时丢失。需 Go 和 Node；去掉 `--native` 可只看静态线索。 |
| `python3 -IB pr_demo.py` | 两个分支合并后出现类型冲突，以及越权写入。 |
| `python3 -IB live_demo.py` | 浏览器、接口与数据库联调。需 Chrome、Node 和 Playwright。 |
| `python3 -IB proof_demo.py` | 重复写入、权限拒绝、跨对象误伤与无关失败。 |
| `python3 -ISB skills/quality-first/examples/migration.py` | 升级、回退及事务失败后，逐行验证零值、空值和其他表。 |
| `python3 -IB assessment.py --demo` | 用故意混合的对错答案演示漏检、误报和错误归因，不是准确率基准。 |
| `python3 -IB verify.py` | 对照[具名清单](cases.txt)检查工具自身的测试是否全部完成；跳过、重复和漏跑均不能通过。 |

[架构审查](skills/quality-first/references/architecture.md) · [项目记忆（可选）](skills/quality-first/references/memory.md) · [数据保护与出站检查](skills/quality-first/references/privacy.md) · [版本核对与回退](skills/quality-first/references/release.md) · [仓库 CI](.github/workflows/quality.yml)

</details>

**下次有人说「测过了」，把这道题发给他。** [实验链接](https://github.com/Junliu1066/quality-first#readme) · [查看原图](docs/images/ledger-zh.png) · [查看源码](proof_demo.py)

## 许可

本项目公开源码，**不采用开源许可证**。本版本适用 [Quality First 个人非商业学习与研究许可协议 1.0](LICENSE)。自然人可在私有环境中为本人非商业学习、研究和实验运行及修改。组织使用、商业 AI 训练或服务、付费工作及再分发须另获事先书面授权。欢迎分享[原仓库链接](https://github.com/Junliu1066/quality-first)。[历史版本](https://github.com/Junliu1066/quality-first/releases)以随附许可为准，既有 MIT 授权不受影响。
