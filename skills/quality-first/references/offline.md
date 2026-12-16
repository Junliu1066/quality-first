# 依赖与写入复核器

## 集成预检（Python 3.11+）

在完整仓库根目录执行下面的命令。若只下载 Skill，请在维护者审核的环境中另备受信策略和适配器。不要用 PR 提交者提供的检查器、策略或测试适配器给该 PR 背书。

```sh
python3 -IB skills/quality-first/scripts/check.py examples/shop --policy examples/policy.json --trusted-adapter examples/adapter.py
```

源码目录仅含扁平的 ASCII 标识符命名 Python 模块，不含缓存、包、链接、第三方依赖或其他文件。自动提取本地静态依赖；常见动态加载、无法解析的导入拒绝分析。不会自动推断写入所有权。策略对象含 `architecture`（下文的图规则，集成模式 owners 必须为 `{}`）、`writers`（每项包含 module、field、owner；对指定文件执行语法扫描）、`cases`（lint、business、regression 三组各自必需的非空用例名数组）。不支持的技术栈用下文的独立图检查和项目原生测试。名称与静态位置不代表运行时身份。

受信单文件适配器在其目录由当前 Python `-ISB` 执行；两个参数依次为组名和源码绝对目录。每组 30 秒，退出 0，stdout 仅输出该组完整的 JSON 对象（用例名映射到布尔值，最多 64 KiB），用 `false` 表达断言失败；不允许重复、跳过、缺失、额外用例或空套件。测试系统自身异常须非零退出。示例只检查合成商店，不能作为任意项目的业务规则。将项目自己的风格检查、授权契约和历史回归映射为对应的具名断言。

退出码：`LOCAL_PASS/0` 本轮指定范围通过；`BLOCK/1` 出现违规、必须复核的写入点或测试失败；`UNVERIFIED/2` 输入不支持、执行异常或证据不全；`STALE/3` 指纹不符。可追加 `--expect 上轮subject值`；匹配也全部重跑。摘要绑定源码、策略、适配器、四个检查脚本及 Python 版本，不绑定外部数据、系统设置或依赖环境，不是签名。每次检查后都应对照实际提交，不能复用旧报告。

**不是沙箱。** 适配器可能运行候选代码并继承当前环境，不能防止恶意代码伪造执行结果、篡改环境或启动子进程。只在无密钥、无特权、有外部资源限额的临时隔离环境使用审核过的输入；不要在私人主机上执行陌生 PR。主动对抗场景须另设隔离执行器与进程外断言。

## Python 属性写入定位

已核实订单对象的取消字段归 `apply_cancel` 管理时，在 Skill 目录用独立 argv 调用：

```sh
python3 -IB scripts/writers.py order.py order.cancelled apply_cancel
```

只解析单个 UTF-8 Python 文件（至多 1 MiB），不导入业务代码；输入为 `接收变量.属性` 和预期函数限定名（如 `Order.apply_cancel`）。列出直接赋值、增量赋值、删除和直接调用 setattr/delattr 的行号、函数和文件摘要。`REVIEW/1` 表示存在其他语法写入点，须复核对象身份；`UNVERIFIED/2` 表示无明确写入、动态字段未解或输入异常。`NO_MATCH/0` 只代表已识别直接写入点未越界。别名、同名不同对象、继承、反射、装饰器间接作用、容器内部修改和外部进程不保证覆盖。检查给定字段时不要仅凭命名宣布重复扣款等后果。

## 跨模块路径与写入者

Python 3.11+ 标准库，只解析两个本地 JSON，不执行项目代码，不调用模型，不安装 Hook。输入必须来自可信人员提供的普通文件，节点名用脱敏逻辑 ID，不传私有路径或密钥。从 Skill 目录运行：

```sh
python3 -IB scripts/boundary.py rules.json facts.json "$EXPECTED_OID"
```

`EXPECTED_OID` 必须独立取得，使用实际提交的 40/64 位小写十六进制 OID 或已核对文件集摘要。下文用示意值，不证明真实代码状态。`rules.json` 是受管规则，不从候选分支取：

```json
{"rules":[{"from":"ui","to":"store","via":"service"},{"from":"domain","to":"store","via":null}],"owners":{"balance":"service"},"noCycles":true}
```

`facts.json` 由可信索引或人工复核后整理，方向为调用者到依赖者。每个节点必须有对应的邻接表。禁止路径的 `via` 为合法必经节点，null 表示无条件禁止。状态键对应所有实际写入者，可以用函数 ID 识别同文件混写。`writes` 必须覆盖配置的所有受管状态；未使用此功能时两边都填空对象。

```json
{"subject":"1111111111111111111111111111111111111111","complete":true,"graph":{"ui":["service","helper"],"helper":["store"],"service":["domain","store"],"domain":[],"store":[]},"writes":{"balance":["service","ui"]}}
```

此例预期报 `ui → helper → store` 和 `ui` 越权写入。只有给定图独立核对过且覆盖相关入口时才能声明 complete；模型提供的图须二次核对。未解析的相关动态调用、写入者不全、索引失败均置 false。不同语言可从 Go 构建图、JS/TS 模块索引、Python 包图或目标平台工具导出并核对，再转为此格式；集成检查器仅自动提取扁平 Python 模块的静态导入，其他语言需自行提供图。源和目标须为不同节点。最多 128 条路径规则、2048 个节点、20000 条边、每个文件 1 MiB；规则为空且关闭全部检查不接受。

- `VIOLATION/1`：每条禁止规则给出一条最短违规路径；报告非归属写入者，启用循环检查时返回一条环。带回源码核实，不把模型推断的边算成真实边。
- `UNVERIFIED/2`：输入缺失、对象不一致、图悬空或格式不符。未能分析不等于合规。
- `NO_MATCH/0`：仅说明提供的图在所列规则下未发现违规，**不能当作 Release Gate 的通过凭证**。脚本核对声明的对象，不验证生成来源、无法证明图完整，不能替代人工语义复核或行为测试。对旧项目分别跑基线和候选，回到边和写入点核对差异；不能用违规总数简单相减。