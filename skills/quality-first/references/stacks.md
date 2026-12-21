---
title: 跨语言审查与按需学习
category: runbook
tags: [go, python, web, sql, review]
---
# 从一次改动追到用户结果

这是一份给当前编程助手的操作规程。静态程序负责找差异、保留出处和检查执行证据；**你负责理解代码、查证假设并实际完成获准的验证**。不是把报告原样复述给用户。以下命令从独立受信的 Skill 目录执行，参数说明见 [PR 指南](pr.md)。

```sh
python3 -IB pr/review.py "$R" --worktree --json
python3 -IB pr/review.py "$R" --base "$BASE" --head "$HEAD_SHA" --deep --locations --json
python3 -IB pr/review.py "$NEW_EXPORT" --before "$OLD_EXPORT" --deep --typescript "$TS_LIB" --json
```

1. **定范围。** 从用户目标、项目规则、已有测试和实际构建入口确定应变与不变项。读 `coverage` 明确工具分析到哪一步，读 `findings` 分清已证违规、缺口和提示。变动的 `subject` 表示要重新核实，不能沿用旧报告。二进制或路径不可读时先修复采集环境。
2. **找真实入口。** 在本地打开 `changed`、`affected`、`impactLinks` 中对应的行，逐跳确认生产者与使用者。链接按 `base`、`candidate` 分开，每个被带入的文件每版只记录首次到达的见证边，行号在使用方，未知为 `null`。不是所有路径，也不是对象相同的证明。不要把两个版本的边拼成一条不存在的调用链。检查旧端、未直接改动的调用者及不应受影响的邻项。动态或跨服务关系可用项目外 `contracts` 扩展。
3. **完成 AI 任务。** 遍历 `reviewTasks`，先做 `joint`，沿同一输入比较各端，再按 `triggers`、`requires` 和 `probe` 补每个栈。每项回填给用户的工程附录：**指纹与版本｜用户动作和不变项｜代码路径与依据｜反例、相邻正常、拒绝｜实测输出差异｜缺证及下一步**。状态 `pending` 是任务，不是测试回执。`--locations` 仅本地使用。不要外发代码、私有字段或身份。
4. **学具体方法。** 按 `topics` 找最接近问题的[标杆卡](catalog.md)，不是同语言就照搬。对 `references` 先读**实现和配套测试**，记录版本、适用条件、不能照搬的一点和能验证它的本地反例。查不到合适做法时，用通用语言、版本、API 和症状在官方文档或上游仓库继续只读查证。用[参考审核](learning.md)核对许可证、实际变更与本地对照；不运行陌生脚本，不自行把候选加入强制规则。
5. **交付行为证据。** 先在隔离环境复现指定错误，确认不是环境失败；正常版从干净初态跑两轮。核对类型、次数、顺序、失败零副作用与相邻路径。项目自己的构建、原生测试、迁移和终端实测不可省。没有执行条件时指出哪一项需要哪套环境，不把静态结论升级为运行成功。

## 选工具，不选通过率

在 `relations` 里随入口分别查生产者和调用者；`possible-import` 只供扩大复核范围。沿引用看到的是静态候选，不是一次真实调用。遇到“方法对了，结果仍错”，按[逐条验证](behavior.md)核实来源选择、操作顺序、正式消费入口和项目测试的区分力。

|层|本地直接查|进一步验证|
|---|---|---|
|Go|包与同包符号、导入关系、选择器写入、JSON 标签、跳测提示。`go-lexical` 是线索，保留缺口。|`--deep` 只编译随附助手，`go/parser` 读取源码字节，不加载被审模块。再用项目实际构建标签、`go test` 和适用的竞态测试核对。跨模块替换、类型身份、条件编译未自动证明。|
|Python|`python-ast` 追踪根和 `src/` 下的包、相对和部分字面动态导入；比较原公开签名、可变默认、静默吞异常，检查测试与夹具变化。|用原调用方式和原数据复测。动态加载、装饰器、运行时修改及同名对象须另证。|
|Java / Kotlin / Swift|按包或可识别模块建立声明、类型、方法调用与部分扩展关系。歧义只扩大范围；`UNSUPPORTED_SOURCE` 保留。|按真实目标核对构建输入、生成代码、语言服务器的接收者和返回类型。用原生构建和测试确认重载、动态分派、实际运行入口；主机测试不代替设备。|
|JS / TS / JSX / TSX / Vue|本地导入、解构、常见字段与路由、模板绑定和部分 `value \|\| 1` 风险。HTML 与 CSS 跟踪相对静态资源引用。|`node-syntax` 仅语法；`typescript-ast` 增加语法树引用与读写。项目仍要跑类型检查、构建、框架编译和真实浏览器，含可访问性、延迟响应、导航后复读。模板、别名和最终样式需另验。|
|数据库|`sql-lexical` 扫描 SQL 文件，`embedded-sql` 标注应用内常见字面查询。检查表读写、删改列、约束、无外层过滤的更新或删除。|在同引擎同版本隔离副本验证锁、索引、事务和真实执行计划。不同 schema 同名、CTE、动态拼接、过程语言与 ORM 不能只依赖词法结果。SQL 文件按潜在敏感数据保护，默认不展示其名称。|
|未适配的技术栈|报告可识别的栈或 `other`；仍查文件、分支、配置、清单和显式契约。|先查工程清单、生成规则、真实调用点与语言服务器，确认该版本的官方解析器或测试入口。找一组上游实现与回归用例，转成最小本地故障实验。缺证继续标记，不因换语言而放弃审查。|

`--deep` 使用已核实的独立系统工具，查找位置为 `/usr/bin`、`/opt/homebrew/bin`、`/usr/local/bin`、`/usr/local/go/bin`，不是项目的 `PATH`。Go 首次要构建临时解析助手。前端实测 Node 24。可选 `TS_LIB` 为仓库外官方 `typescript@5.9.3` 的 `lib/typescript.js` 绝对路径，只接受已固定 SHA-256 的文件，不自动下载或安装。工具缺少或不受信时保留缺口。请使用静止的受信工具与仓库；临时目录不是沙箱。`--managed` 与[原生测试](native.md)的隔离要求相同，不能与联网选项混用。

## 可复核的上游样本

下面的链接用于定位，不表示已运行上游测试或获得复制许可。传 `--study` 才会通过本机已登录的 `gh` 向 github.com 请求本轮涉及的下列固定文件，核对实现与测试的字节摘要。**不发送项目路径、代码、日志和查询词**；访问的公共仓库会反映参考主题。`matched` 仅指两个文件与固定版本一致，不表示已对比最新版本、理解实现或通过业务验证。无对应样本、不可用、内容不符均需进一步复核。学习由宿主 AI 完成，不在后台训练或自动修改规则。

|对读范围|可试验的问题|不应推断|
|---|---|---|
|Go 1.26.4 [编码](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode.go#L735) / [省略测试](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode_test.go#L52)|标记前后分别序列化零、空和正常值，比较键集。|不能推断缺失就等于零。|
|CPython 3.13.13 [语法树](https://github.com/python/cpython/blob/01104ce1beb3135c2e0c01ec835b994c1f55a1c0/Lib/ast.py#L30) / [解析用例](https://github.com/python/cpython/blob/01104ce1beb3135c2e0c01ec835b994c1f55a1c0/Lib/test/test_ast/test_ast.py#L122)|同一断言在提前返回前后是否都真正执行？|解析成功不表示函数被调用。|
|TypeScript 5.9.3 [源码解析](https://github.com/microsoft/TypeScript/blob/c63de15a992d37f0d6cec03ac7631872838602cb/src/compiler/parser.ts#L1344) / [增量测试](https://github.com/microsoft/TypeScript/blob/c63de15a992d37f0d6cec03ac7631872838602cb/src/testRunner/unittests/incrementalParser.ts#L124)|改动前后，导入和属性访问是否仍指向同一处？|语法结构不等于类型、数据或可见页面正确。|
|SQLite 3.50.4 [删列实现](https://github.com/sqlite/sqlite/blob/8ed5e7365e6f12f427910188bbf6b254daad2ef6/src/alter.c#L2172) / [删列测试](https://github.com/sqlite/sqlite/blob/8ed5e7365e6f12f427910188bbf6b254daad2ef6/test/alterdropcol.test#L35)|删改列后，旧端和新端能否读回原值？|重建列不等于恢复数据，SQLite 结果不能代替别的方言。|

```sh
python3 -IB pr/review.py "$R" --worktree --study --json
python3 -ISB examples/migration.py
```

第二条只用合成内存库：故障退版把 `0` 写成 `NULL`，必须出现 `ZERO_LOST`；正确退版两轮保留旧行、新行、空值和相邻表，非法写入整批回滚。不要给演练传真实数据库。其他栈或自有样例请按[反证指南](proof.md)单独设计。
