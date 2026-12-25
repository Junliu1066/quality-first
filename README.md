# Quality First

### AI 说「修好了」。把 Bug 放回去，测试会红吗？

Quality First 是给 AI 编程助手用的**交付验收 Skill**。让你的 AI 从用户操作出发，找一个能让错误代码露馅的例子，验证修复，再查有没有顺手弄坏别的功能。

**[下载 2.0 预览版 Skill ↓](https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-skill-1.1.0-rc.1-5005ca13d8db.zip)**　·　[跑一次本地演示](#快速试用)　·　[查看发布说明](https://github.com/Junliu1066/quality-first/releases/tag/qf2-preview-5005ca13d8db)　·　[English](README.en.md)

沿用你的编程助手和项目测试。无需额外模型密钥或常驻服务。仅限[个人非商业学习与研究](LICENSE)。

## 连跑四轮，错误版和修复版全绿

在[这个可复现的例子](behavior_demo.py)里，用户把数量从 `4` 改成 `0`，保存，关掉页面，再打开。

**数据库里是 `0`，用户眼前还是 `4`。**

| 操作 | 错误版 | 修复版 |
|---|---|---|
| 运行原项目测试 | 四轮均通过 | 四轮均通过 |
| 保存 `0`，独立读回数据库 | `0` | `0` |
| 从应用入口读取，再重新打开 | 两次都是 `4` | 两次都是 `0` |
| 操作另一个对象 | 仍为 `6` | 仍为 `6` |
| 无权限时尝试写入 | 没有写入 | 没有写入 |

罪魁祸首只有一行：`current or previous`。它把合法的 `0` 当成了缺失值。原测试确实跑到了这一行，可它测的是 `4 → 4`，读新值和读旧值都能拿满分。

演示会在隔离副本里故意让程序**永远返回旧值**。原测试照样通过，独立读回却当场抓住了它。现在你知道该补哪条测试了：`4 → 0 → 重新打开`。

## 拿你刚改完的功能试试

解压上面的 Skill 预览包，把整个 `quality-first/` 目录交给编程助手，或让它直接读取其中的 `SKILL.md`。然后复制这段话：

> 用 Quality First 只读验收这次改动。假设最关键的一行修复没生效，哪个用户操作能最快暴露它？用项目现有工具验证，再检查一个不该受影响的功能和一个本该被拒绝的操作。给我复现步骤、预期与实际结果，没跑过的单列。不要改代码。

**换个项目，正确答案也会变。** 商品库存应该显示最新值，已签合同却可能必须保留签署时的版本。预览版把判断依据留在项目里，换一个助手也能查到当初为什么这么定。

| 什么时候用 | 可以直接问你的 AI |
|---|---|
| 第一条业务跑通 | 哪段实现值得后面照着写？把适用条件和反例写成一页项目规范，先给我审。 |
| 两个分支准备合并 | 各自都通过，合起来会不会重复扣一次款？ |
| 准备交付 | 网页上禁用了操作，批量导入还能绕过去吗？查实际写入。 |
| 老问题再次出现 | 上次的测试为什么没拦住？这次应留下哪个最小反例？ |

[预览版接入指南](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/adapters/README.md) · [工程经验库](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/experience.md) · [审查自己的项目](#审查自己的项目) · [读懂报告](#读懂报告)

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

把完整的 [skills/quality-first](skills/quality-first) 目录放到客户端支持的技能目录，保留所有子目录；也可以让助手直接阅读 [SKILL.md](skills/quality-first/SKILL.md)。第一次可以这样说：

> 用 Quality First 只读审查这次修改。从用户操作开始，找到决定结果的代码和其他读取同一数据的入口。挑一个能让错误实现露馅的输入，再检查一个相邻正常场景和一个应拒绝的操作。告诉我原测试发现了什么、你另外验证了什么、哪些还不知道。不要修改项目或提交代码。

助手负责从需求、示例和已确认的历史约定中提取规则。工具负责追踪改动、记录执行范围、比对实际结果。**单独运行命令行不会启动 AI，也不会自动理解产品需求。**

![从确认规则到寻找反例，再到实际验证](docs/images/workflow.jpg)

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

## 许可

本项目公开源码，**不采用开源许可证**。本版本适用 [Quality First 个人非商业学习与研究许可协议 1.0](LICENSE)。自然人可在私有环境中为本人非商业学习、研究和实验运行及修改。组织使用、商业 AI 训练或服务、付费工作及再分发须另获事先书面授权。欢迎分享[原仓库链接](https://github.com/Junliu1066/quality-first)。[历史版本](https://github.com/Junliu1066/quality-first/releases)以随附许可为准，既有 MIT 授权不受影响。
