# [![Quality First：确认规则，寻找反例，实测验证](docs/images/workflow.jpg)](#三张小票哪张算错了)

**向优秀开源项目学工程方法，向用户确认业务规则，从历史错误中学会防止复发。**

Quality First 帮 AI 编程助手回答两个问题：**写之前，凭什么选这种做法？写之后，怎么证明它没把原来的功能改坏？** 助手提出能推翻自己结论的反例，独立维护的测试判断结果。换了模型，项目的标准和历史用例仍能复用。

[看学习流程](#从开源项目到验收标准) · [试一道题](#三张小票哪张算错了) · [看复核过程](#除了算错钱还能查出什么) · [运行演示](#运行演示) · [使用 Skill](#用-ai-复核一次改动) · [English](README.en.md) · [仅限个人非商业学习与研究](LICENSE)

## 从开源项目到验收标准

```mermaid
flowchart TD
    A[开源模块的源码、测试和修复记录] --> D[提出候选做法]
    B[用户确认的业务规则] --> D
    C[项目决策和历史反例] --> D
    D --> E[用反例和正常对照验证]
    E --> F{独立评审是否采纳？}
    F -->|否| G[保留疑点或弃用]
    F -->|是| H[维护者更新项目规则和必测用例]
    H --> I[每次改动按同一标准复测]
    I -->|记录结果，下次召回| C
```

**怎么选标杆？** 从[收录的 15 个模块](skills/quality-first/references/catalog.md)里按问题找实现。例如，研究队列去重看 Kubernetes，研究架构违规复发看 ArchUnit。沿固定版本的源码、测试和修复记录，找出它防住了哪种错误，再判断自己的项目有没有同样的风险。

**怎么定标准？** 依次做[四层对照](skills/quality-first/references/baseline.md)：行业底线看职责和失败隔离，技术栈看版本与依赖，业务场景看是否解决同一个问题，最后以本项目确认的行为为准。开源项目可以教我们怎么测计价边界，但不能替店主决定要不要打折。

**如何把经验变成验收？** 例如“导出新增格式，随时能回滚”，不要只在两个空库里各跑一遍。先让新版写入，再让旧版读取同一份数据。[六张工程验收经验卡](skills/quality-first/references/acceptance.md)按改动选反例，列出可观察的失败、正常对照、恢复办法和不能照搬的条件。另有 [GitHub 与 Cloudflare 事故复盘练习](skills/quality-first/references/acceptance.md#incidents)。

<details>
<summary><strong>看一个真实案例：违规从 1 条变成 1 条，为什么还要拦？</strong></summary>

[ArchUnit 的源码、测试与修复记录](skills/quality-first/references/catalog.md#L109-L113)给了我们一个思路：记住具体违反了哪条规则，别只记违规总数。把它用在「页面访问存储必须经过服务层」这条项目约定上：

| 访问路径 | 改动前 | 改动后 | 判断 |
| --- | --- | --- | --- |
| 页面 → 工具 A → 存储 | 有 | 无 | 旧问题已修复 |
| 页面 → 工具 B → 存储 | 无 | 有 | 新问题，仍须拦截 |
| 页面 → 服务层 → 存储 | 允许 | 允许 | 正常对照 |

于是有了一条可执行的标准：**修掉旧的违规路径，不能抵消新增的违规路径。** `delta` 对比两版依赖图，把新增、遗留和消除的问题分开报告。[本项目的回归测试](tests/test_benchmark.py#L68-L72)要求它同时指出新增的 B 和消失的 A，并返回失败退出码。

</details>

<details>
<summary><strong>自动学习到哪一步？展开看一次改动如何影响下一次复核</strong></summary>

| 时机 | 显式调用后，工具会做什么 |
| --- | --- |
| 动手前 | `recall` 按项目和模块取回已确认的决定、候选参考与历史问题；`match` 从本地索引筛选同技术栈、同场景的模块。 |
| 发现好做法 | `compare` 检查对照材料是否缺失、冲突或过期。`learn` 登记固定链接、许可、适用范围、例外和正反用例，只形成候选。 |
| 修改后 | `memory.py run` 在支持的 Python 集成检查中按用例记录结果。同一检查环境下，失败用例在新版通过记为 `RETESTED`，之后再失败记为 `REOPENED`。删掉旧用例会暂停学习。 |
| 条件变化时 | 用户确认新业务约定后，`recall` 会把旧约定下的参考标为 `REVIEW_REQUIRED`。主动运行 `watch` 可联网检查公开上游的实现与测试是否变化，提示重新评估。 |

例如，项目原先规定「预览只读」，后来允许自动保存草稿。助手下次复核时要重新区分「允许写草稿」和「禁止发布正式报告」，并验证保存失败后预览仍可用。旧规则不能原样照搬，发布限制也不能顺手删掉。

**自动化负责找线索、比差异、记结果。** 工具不会在后台抓取仓库或训练模型。业务变更由用户确认，正式标准由维护者独立审核；AI 不能自行改写测试、降低门槛或批准合并。

[外部学习与版本复核](skills/quality-first/references/learning.md) · [本地记忆与回归追踪](skills/quality-first/references/memory.md)

</details>

## 三张小票，哪张算错了？

商店只有一条计价规则：**每件 100 分，不打折。** 下面是同一段程序算出的三笔订单。

![11 件收 1100 分，12 件收 1100 分，13 件收 1300 分](docs/images/receipts.jpg)

<details>
<summary><strong>展开答案 · 为什么只测两边会漏掉这个错误？</strong></summary>

中间那张。12 件应收 **1200 分**，程序少收了 100 分。看看[演示中的这行代码](demo.py#L43)：

```python
return n * 100 - (100 if n == 12 else 0) if n else "0"
```

`n == 12` 偷偷加了一条优惠。11 件和 13 件都不会触发它，所以只测这两笔，错误就藏住了。修复时要让 12 件恢复原价，还要确认左右两笔没变。

| 数量 | 修复前 | 修复后 |
| --- | ---: | ---: |
| 11 件 | 1100 分 | 1100 分 |
| **12 件** | **1100 分** | **1200 分** |
| 13 件 | 1300 分 | 1300 分 |

[查看修复后的计价函数](examples/shop/pricing.py) · [查看测试怎样判断对错](examples/adapter.py)

</details>

## 除了算错钱，还能查出什么？

同一个商店示例里，页面还绕过了服务层，两个函数都能改总价。点开下面的复核记录，看看每种问题需要什么证据。

<details>
<summary><strong>架构边界 · 页面没有直接访问存储，为什么仍被拦下？</strong></summary>

```text
ui ──→ service ──→ helper ──→ store    经过服务层
 └───────────────→ helper ──→ store    绕过服务层
```

只查页面有没有导入 `store` 会漏掉第二条路径。检查器沿依赖图追到 [helper](examples/shop/helper.py)，发现页面经它也能抵达存储。第一条路径正确，并不能抵消第二条违规路径。

[看边界规则](examples/policy.json) · [看修复后的页面](examples/shop/ui.py)

</details>

<details>
<summary><strong>状态归属 · 点击一次，谁能改掉订单总额？</strong></summary>

错误版里，`render` 算出总额，`click` 又直接把同一个 `view.total` 清零。检查器报告两个写入位置：`render:5` 和 `click:8`。修复后，[点击事件只调用渲染函数](examples/shop/ui.py)，总额只在一处写入。

</details>

<details>
<summary><strong>实测效果 · 展开查看修复前后的终端输出</strong></summary>

```text
Broken       BLOCK
  architecture: ui -> helper -> store
  writers: render:5, click:8
  lint no-mutable-default
  business unit-price, twelve-items, save-once
  regression zero-int, reject-boolean, reject-negative, rejected-save-no-write
Repaired     LOCAL_PASS
  lint 3 passed
  business 6 passed
  regression 6 passed
Edited       STALE
Empty suite  UNVERIFIED
```

修复后，示例的 15 项检查通过。随后程序又改了文件，旧结果立即失效。最后，演示让适配器返回空结果，检查器也没有把“零失败”当作通过。

</details>

## 运行演示

需要 Git 和 Python 3.11 或更高版本。演示只用 Python 标准库，克隆后可离线运行，无需模型或 API 密钥。

```sh
git clone https://github.com/Junliu1066/quality-first.git
cd quality-first
python3 -IB demo.py
```

演示在临时目录中创建有问题的商店代码，修复后重新检查，再模拟两种容易被误判为通过的情况。

| 阶段 | 结果 | 如何解读 |
| --- | --- | --- |
| `Broken` | `BLOCK` | 12 件计价错误；页面还绕过服务层访问存储，两个入口写入同一字段。 |
| `Repaired` | `LOCAL_PASS` | 修复后，3 项代码检查、6 项业务检查和 6 项回归检查通过。 |
| `Edited` | `STALE` | 受检内容又变了，不能沿用上一份结果。 |
| `Empty suite` | `UNVERIFIED` | 没有执行有效用例，不能把“零失败”当成通过。 |

演示成功退出，表示它观察到了这四种预期结果。要判断某一份代码是否通过，请直接运行下文的检查器。

## 高风险业务：测试能抓住什么错误？

新功能和修复从[工程检查表](skills/quality-first/references/engineering.md)开始：明确谁决定规则，谁写数据，失败时哪些操作不能发生。普通局部改动做对应检查；涉及权限、金额、写入、共享状态等关键行为，再用同一批输入证明故障版按预期失败，当前版从干净初态连续两轮满足规则，相邻与负向场景也成立。

运行 `python3 -IB proof_demo.py`。这次用独立 SQLite 连接查账：重试同一笔 300 分订单，错误版写两笔、正确版写一笔；另一个账号的同名订单仍成功，未授权用户没有写入。错因不符、变体没有改变行为都不算证明。见[如何为自己的业务构造对照](skills/quality-first/references/proof.md)。命令行只验证明确指定的样例，不会在其他项目中自动启用。

运行 `python3 -ISB skills/quality-first/examples/rollback.py`，用一次性 SQLite 比较旧读者与兼容读者。出现 `INCOMPATIBLE` 是这次演练要抓到的错误；再看 `afterFallback` 是否保留三条记录。脚本不接受项目或数据库路径，退出 0 也不代表你的应用能安全回滚。

另可运行 `python3 -IB live_demo.py`，需要受信的本机 Chrome、Node 和可由浏览器探针解析的 Playwright。解压后先从包根运行 `node -p "require.resolve('playwright', {paths: ['./skills/quality-first/scripts']})"` 检查依赖。它们不随包分发，缺失时联调未验证。此演示检查浏览器、接口和 SQLite 的实际联动，不替代手机实测。

## 用 AI 复核一次改动

将整个 [quality-first 目录](skills/quality-first) 复制到支持 Agent Skills 的本地客户端技能目录，保留 `references/`、`scripts/` 和 `examples/`。如果客户端不自动加载技能，可以直接指定 [SKILL.md](skills/quality-first/SKILL.md)。在个人练习项目中试试这段指令：

> 复核这次改动，先不要改代码。找一个能推翻当前实现的最小输入，再选一个相邻的正常输入。检查是否绕过模块边界、是否有多个入口写同一状态。运行已有测试，分别报告预期、实际结果和没验证的部分。不要替我批准合并。

以商店为例，除了检查 12 件是否收取 1200 分，还要确认 11 件和 13 件的价格不变。数量为零时，整数 `0` 和字符串 `"0"` 显示相同，但只有前者满足返回类型约定。

## 测试数据能不能传？这批要不要发版？

真实账号、API Key、密码、原始日志和用户测试数据不随项目交付。用隔离的合成样例开发，原始证据只在本地受控保存。**日常修改只给发版建议；正式改版本、打标签、上传或安装前，按对象和动作确认。** 下面两条命令分别核对一份明确文件、当前仓库与本地缓存，不联网、不写 Git：

```sh
python3 -IB skills/quality-first/scripts/outbound.py files README.md
python3 -IB skills/quality-first/scripts/delivery.py . --base refs/remotes/origin/main
```

`NO_MATCH` 只表示指定字节未命中，不能自动上传。工作区里已经删掉的密钥，可能仍在暂存区或中间提交。按[数据保护指南](skills/quality-first/references/privacy.md)分别查暂存、待推历史和实际压缩包。仅有缓存时即使相差 0 个提交也不能证明线上同步；有脏文件、分叉或缺失项，先保全并核实，不替用户覆盖。见[版本选择、同步与回退](skills/quality-first/references/release.md)。这是本地预检，不是自动启用的 Git Hook。

## 单独运行离线检查器

```sh
python3 -IB skills/quality-first/scripts/check.py examples/shop \
  --policy examples/policy.json \
  --trusted-adapter examples/adapter.py
```

随附的[商店示例](examples/shop) 应返回 `LOCAL_PASS`。[策略](examples/policy.json)规定必须执行哪些用例，[适配器](examples/adapter.py)负责运行它们。接入个人项目时，把这两者放在待检查目录之外，先用一份已知错误的代码确认测试确实会失败，再跑正常对照。

**检查器不是沙箱。** 示例适配器会导入候选代码。只在隔离、临时、无凭据的环境中运行已审核的受信输入。集成导入图分析仅支持受限的扁平 Python 模块；其他技术栈可向[边界检查器](skills/quality-first/scripts/boundary.py)提供可信依赖图。详见[适配器协议与限制](skills/quality-first/references/offline.md)。

## 按问题查指南

| 想解决的问题 | 从这里开始 |
| --- | --- |
| 需求有两种解释，哪些差异需要问用户？ | [业务确认](skills/quality-first/references/business.md) |
| 超时后能重试吗？灰度没报错就能扩大吗？ | [重试与并发](skills/quality-first/references/acceptance.md#case-03) · [发布与恢复](skills/quality-first/references/acceptance.md#case-06) |
| 同名用例都运行了，能证明业务正确吗？ | [原生执行记录](skills/quality-first/references/native.md) · [故障对照](skills/quality-first/references/proof.md) |
| 如何防止一个页面修改导致另一处失效？ | [关联范围](skills/quality-first/references/discovery.md) · [跨端验收](skills/quality-first/references/surfaces.md) · [Android 设备](skills/quality-first/references/android.md) |
| 页面经工具函数写数据库，怎么找出绕行路径？ | [架构边界与状态归属](skills/quality-first/references/architecture.md) |
| 如何选取值得借鉴的源码和测试？ | [15 个模块对照](skills/quality-first/references/catalog.md) · [四层对照标准](skills/quality-first/references/baseline.md) |
| 如何保留历史反例，分批复核重构？ | [本地项目记忆](skills/quality-first/references/memory.md) · [分批治理](skills/quality-first/references/governance.md) |

例如，查找 Vue 状态管理的参考实现：

```sh
python3 -IB skills/quality-first/scripts/benchmark.py match --stack vue --topic state
```

`match` 从本地索引查找固定版本的源码与测试，不代表对整个上游项目的推荐。`watch` 会通过 GitHub CLI 联网查询上游；本地项目记忆需显式调用。

## 验证工具本身

运行 `python3 -IB verify.py` 检查工具自身的测试套件。仓库的 [CI](.github/workflows/quality.yml) 不会验证你的项目。`LOCAL_PASS` 只对应本次检查的内容和用例，不代表人工批准或发布授权。

## 许可与版本

本版本采用 [Quality First 个人非商业学习与研究许可协议 1.0](LICENSE)，不是开源许可证。允许自然人在私有环境中为本人非商业学习、研究和实验运行及修改。未经另行书面授权，不得用于组织活动、商业 AI 训练或服务，也不得将原版或修改版另行分发。欢迎分享[原仓库链接](https://github.com/Junliu1066/quality-first)。

[历史发行版](https://github.com/Junliu1066/quality-first/releases)以各自随附的许可为准。此前已按 MIT 授予的权利不因本次变更而撤销。
