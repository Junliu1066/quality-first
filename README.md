# Quality First

**让 AI 在改代码之前找到受影响的功能，在交付之前拿出没有改坏它们的证据。**

[快速开始](#快速开始) · [跨语言审查](#跨语言审查) · [用在自己的项目](#用在自己的项目) · [开源学习](#开源学习) · [验证与边界](#验证与边界) · [English](README.en.md)

Quality First 是一套给 AI 编程助手使用的 **Agent Skill 和本地检查工具**。可以只给它一次未提交的修改、两个版本的目录，或者一条 PR。没有项目配置也能开始。你得到的是具体的影响路径、反例和还没验证的部分，而不是一个含义模糊的分数。

> 本仓库公开源码，采用[个人非商业学习与研究许可](LICENSE)，不是开源许可证。使用范围见文末。

## 一个零值，为什么两端都读丢了？

数据库里某件商品的库存为 `0`。Go 接口给字段加上 `omitempty`，正常库存仍能读取。只测 `7` 件时看不出问题，直到有人打开库存为零的商品。

```mermaid
flowchart LR
    A[SQLite · 库存为 0] --> B[Go · 序列化]
    B -->|省略字段| C[JS 展示 · 缺失]
    B -->|省略字段| D[Python 报表 · 缺失]
    B -->|保留字段| E[两个读者都收到整数 0]
```

[这个例子可以实际运行](stack_demo.py)。读者和数据保持不变，只改变生产者的序列化方式：

| 输入 | 错误版 JS / Python | 保留字段版，两轮 | 为什么要测 |
|---|---|---|---|
| `0` | `missing` / `missing` | `0` / `0` | 零库存和没有数据含义不同 |
| `7` | `7` / `7` | `7` / `7` | 修零值时没有破坏正常商品 |
| `-1` | 两边都没收到 | 两边仍没收到 | 不能靠放宽校验修复 |

**这个项目要求保留零，别的项目不一定。** 工具根据代码发现风险，AI 回到你的业务约定判断对错，再用真实结果验证。这个例子不把库存、字段名或目录写成全局规则。

## 快速开始

在 macOS 或 Linux 上准备 Python 3.11+。静态示例不需要模型密钥、数据库服务或第三方 Python 包。若正在预览尚未合并的 PR，请下载该分支的源码，在解压后的根目录直接运行最后一条命令。

```sh
git clone https://github.com/Junliu1066/quality-first.git
cd quality-first
python3 -IB stack_demo.py
```

第一条演练会报告 `GO_JSON_OMIT`，找到 JS 展示、Python 报表和调用报表的上层入口，排除无关文件。`UNVERIFIED` 是预期结果：这时只分析了代码。要实际读写合成数据，有受信的本机 Go 和 Node 时再运行：

```sh
python3 -IB stack_demo.py --native
```

这条命令只运行示例自建的 SQLite、Go、JS 和 Python 代码。JS 逻辑运行在 Node 中，不等于真实浏览器页面已经通过。两个演练都不接收你的项目代码。

### 直接交给 AI

把完整的 [skills/quality-first](skills/quality-first) 目录复制到支持 Agent Skills 的客户端，保留其所有子目录。也可直接让助手读取 [SKILL.md](skills/quality-first/SKILL.md)。更新前保留原副本；不必改项目配置。

> 用 Quality First 只读审查这次改动。先告诉我用户会看到什么变化，再追到读取和写入它的其他入口。找一个能让错误版失败的输入、一个相邻正常输入和一个应拒绝的输入。遇到不熟悉的技术，查对应版本的官方实现和测试。只做已获授权的验证，区分实测、推断和没测的部分。

助手负责读需求、查代码和学习。命令行负责提取事实、给出待查任务、复核执行结果。**单独运行命令不会启动另一个 AI，也不会把代码上传给模型。**

## 跨语言审查

不同语言共用一条审查路径：**用户动作 → 入口 → 规则由谁决定 → 谁能写入 → 哪些地方会读到 → 用户实际结果**。两版分别追踪，删除旧接口后仍可从旧版找出静态可识别的使用方。

| 技术栈 | 默认能查什么 | 如何补足证据 |
|---|---|---|
| Go | 模块导入、同包符号、字段写入、JSON 省略风险、部分跳测 | `--deep` 用 `go/parser` 解析源码；再跑实际构建、具名测试和适用的竞态检查 |
| Python | AST、`src/` 布局、相对导入、公开签名变化、可变默认值、异常吞没、测试和夹具变化 | 按旧调用方式实测，检查重复调用与异常副作用 |
| JS、TS、JSX、TSX、Vue | 导入、解构、模板绑定、字段读写、请求路径、零值回退 | 可用 Node 语法检查和独立 TypeScript 语法树；项目类型检查、框架构建和浏览器验证另做 |
| HTML、CSS | 页面引用的脚本、样式表和部分嵌套资源 | 对照真实部署路径、不同屏幕、键盘和可见结果 |
| SQL 和应用内查询 | 表的读写关系、删改列、约束和无外层过滤条件的批量写入 | 用同方言的隔离数据验证旧行、失败回滚、退版和索引。内置 SQLite 演练不替代其他数据库 |
| 其他语言或框架 | 文件、历史、验收清单、显式契约及可识别的共享数据线索 | AI 查工具链和上游测试，用语言服务器、原生构建与反例补证。没有解析器不等于没有影响 |

[跨栈取证指南](skills/quality-first/references/stacks.md)说明每个解析器的适用范围、可选工具版本和未知情况。语法检查不是类型检查，字段同名不是同一对象，静态路径也不能证明代码真的执行过。

## 用在自己的项目

从独立、可信的工具副本运行。下面的变量由你指定，`R` 是项目根目录，`BASE` 是已核实的目标提交完整 SHA 或完整分支引用。Git 模式需要完整仓库及 `/usr/bin/git`，建议 2.38+。**默认不拉取、不切换分支、不改索引、不运行目标代码。**

```sh
QF="$PWD/skills/quality-first"
python3 -IB "$QF/pr/review.py" "$R" --worktree --locations
python3 -IB "$QF/pr/review.py" "$NEW_EXPORT" --before "$OLD_EXPORT" --json
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --head HEAD --deep --json
```

- **改动还没提交**：第一条比较当前文件和 HEAD，包括未忽略的新文件。暂存区与工作区不同会提醒，不能用它代替真正要提交的对象。
- **没有 Git**：第二条比较两份独立的干净导出目录。不是三方合并。
- **准备合并**：第三条在独立对象库预合并，对照目标与合并结果。`--deep` 仅调用独立解析工具。JSON 的 `impactLinks` 给出关联路径，`reviewTasks` 给 AI 列出与该版本绑定的待查动作。`--locations` 仅供本地显示相对路径，默认匿名。

### 多人、多 AI 和 GitHub

```sh
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --peer refs/heads/another --locations
python3 -IB "$QF/pr/review.py" --github "$REPO" --target main --json
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --head "$HEAD_SHA" --github "$REPO" --target main --pr "$PR"
```

`--peer` 检查并行改动与目标、当前候选的冲突和交叉影响。**各分支单独通过不代表合并后通过；提交历史分叉也不代表文件冲突。** `--github` 要求授权和已登录的 `gh`，`REPO` 取 `OWNER/REPO`。概览查分支与开放 PR；指定 PR 再核对当前提交、独立批准、讨论、经典保护和预合并检查来源。它不替你审批、合并或设置后台监听。

当项目有明确的写入归属、禁止依赖、跨服务契约或必测清单时，用 `--policy` 指定**候选之外由维护者保护的规则**。只有已审代码和隔离环境同时具备，才按 [PR 审查指南](skills/quality-first/references/pr.md)固定指纹并用 `--managed` 对照目标、候选、合并与合并复测。它不是沙箱。

| PR 检查退出码 | 该怎么做 |
|---|---|
| `1 BLOCK` | 处理已发现的冲突、明确违规、必测失败或敏感内容拦截 |
| `3 STALE` | 版本、规则或工具已变，重新核对 |
| `2 UNVERIFIED` | 补齐缺失证据。未运行代码也会得到这个结果，不要当成已证实故障 |
| `0 SCOPED_CHECK` | 指定范围完成，仍需适用的业务验收和审批；`authorized` 始终为 `false` |

## 开源学习

AI 应当向上游学习**怎样发现错误**。例如先读 Go 的[字段省略实现](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode.go#L735)和[对应测试](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode_test.go#L52)，再回到你自己的项目问：哪些字段必须出现？零和未知能否互换？旧端如何处理？最后把答案做成可重复的测试。

```sh
python3 -IB "$QF/scripts/benchmark.py" match --stack vue --topic state
python3 -IB "$QF/pr/review.py" "$R" --worktree --study --json
```

第一条从[15 个固定版本的模块](skills/quality-first/references/catalog.md)离线找参考。第二条是可选联网核对：按受影响的技术栈核对 Go、CPython、TypeScript、SQLite 四组公开实现和配套测试的固定摘要，不向上游发送你的代码。`matched` 只说明上游文件与固定版本一致，不证明你的功能正确。

找不到合适参考时，助手应继续查对应版本、源码、测试和不适用条件。经用户选择，可通过[本地记忆](skills/quality-first/references/memory.md)保留项目决定、失败用例与复测历史。候选做法须独立评审才能成为项目规则，不能用学习结果自动降低标准。[标杆比较方法](skills/quality-first/references/baseline.md) · [复核上游变化](skills/quality-first/references/learning.md)

## 验证与边界

在仓库根目录运行。示例以出现指定的故障和正确对照为成功，不代表你的项目已通过。

| 命令 | 亲自验证 |
|---|---|
| `python3 -IB pr_demo.py` | 两个分支各自正常，合并后失败；另查预览跨模块写入 |
| `python3 -ISB skills/quality-first/examples/migration.py` | 错误退版把零变成空值；正确版保留旧行、新行、空值和相邻表，非法写入整批回滚 |
| `python3 -ISB skills/quality-first/examples/rollback.py` | 新旧数据混存时，旧读者能否恢复服务 |
| `python3 -IB proof_demo.py` | 重试重复写入、权限拒绝、跨账号影响与无效反证 |
| `python3 -IB live_demo.py` | 浏览器、后端和 SQLite 分别及联调验证。另需本地 Chrome、Node 和 Playwright |
| `python3 -IB demo.py` | 计价边界、间接越层、重复写入、过期结果与空测试 |
| `python3 -IB verify.py` | 核对工具本身的每一项具名用例，漏跑、跳过或重复均不能通过 |

<details>
<summary>练习：三张小票，为什么只测两边还不够？</summary>

每件 100 分，不打折。先猜哪张错了：

![11 件收 1100 分，12 件收 1100 分，13 件收 1300 分](docs/images/receipts.jpg)

12 件应收 1200 分。11 件和 13 件都正常，只有中间一笔少收了 100 分。试运行 `demo.py`，再看[计价逻辑](examples/shop/pricing.py)、[独立断言](examples/adapter.py)和[离线适配器协议](skills/quality-first/references/offline.md)。旧的 `check.py` 仅集成扁平 Python 示例，和上面的通用 PR 检查器范围不同。

</details>

<details>
<summary>从写代码到交付：按问题找指南</summary>

![确认规则、寻找反例、实测验证](docs/images/workflow.jpg)

- 写之前：[确认业务不变项](skills/quality-first/references/business.md) · [工程检查表](skills/quality-first/references/engineering.md) · [架构边界](skills/quality-first/references/architecture.md)
- 写之后：[反例](skills/quality-first/references/challenge.md) · [业务反证](skills/quality-first/references/proof.md) · [原生执行清单](skills/quality-first/references/native.md) · [验收经验](skills/quality-first/references/acceptance.md)
- 跨端：[关联扫描](skills/quality-first/references/discovery.md) · [界面与存储实测](skills/quality-first/references/surfaces.md) · [Android](skills/quality-first/references/android.md)
- 交付：[分批治理](skills/quality-first/references/governance.md) · [测试数据与出站检查](skills/quality-first/references/privacy.md) · [版本同步与回退](skills/quality-first/references/release.md)

</details>

[仓库 CI](.github/workflows/quality.yml) 验证的是工具本身，不会自动接管其他项目。不要在有密钥、个人数据或生产权限的环境执行陌生 PR。提交前查真正的暂存对象，推送前查全部新增历史；外发内容和发布授权另核。

## 许可

本版本采用 [Quality First 个人非商业学习与研究许可协议 1.0](LICENSE)。允许自然人在私有环境中为本人非商业学习、研究和实验运行及修改。未经另行书面授权，不得用于组织活动、商业 AI 训练或服务，也不得将原版或修改版另行分发。欢迎分享[原仓库链接](https://github.com/Junliu1066/quality-first)。[历史发行版](https://github.com/Junliu1066/quality-first/releases)以其随附许可为准。此前已按 MIT 授予的权利不因本次变更而撤销。
